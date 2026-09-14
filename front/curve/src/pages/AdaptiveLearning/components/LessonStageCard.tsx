import type { ReactNode } from 'react'
import { Box, Typography } from '@mui/material'
import { tokens, iconSize, radii } from '../../../theme/tokens'
import { Card } from '../../../shared/components/Card'
import { Chip } from '../../../shared/components/Chip'
import { MarkdownText } from '../../../shared/components/MarkdownText'
import { AppIcon } from '../../../shared/icons/AppIcon'
import type { IconName } from '../../../shared/icons/AppIcon'
import { sourceCitationLabel, stageKindLabel } from '../../../shared/api/adaptiveLearningMappers'
import type { LessonStageOut, SourcePackEntry } from '../../../shared/types/adaptiveLearning'

interface Props {
  stage: LessonStageOut
  sources: SourcePackEntry[]
  selectedChoice: number | null
  dontKnowSelected: boolean
  onSelectChoice: (index: number) => void
  onToggleDontKnow: () => void
  busy: boolean
  /** Revisited via «برگشت»: the question was already answered, so the choices
   * are locked and the help controls are hidden. */
  answered?: boolean
  /** Set after a wrong attempt (or a proactive tap) — «راهنمایی» /
   * «ساده‌تر توضیح بده» have no dedicated generation endpoint, so this is a
   * fixed, honest nudge rather than fabricated AI-personalized content. */
  helpMessage: string | null
  onRequestHint: () => void
  onRequestSimpler: () => void
  wrongBanner: boolean
}

const STAGE_ICON: Record<string, IconName> = {
  explanation: 'book',
  example: 'flask',
  question: 'target',
  remedial: 'book',
  summary: 'check',
}

/** One lesson stage (explanation/example/question/remedial/summary), shown
 * alone with a collapsed source disclosure. The primary action lives in the
 * page's fixed action bar, not here. */
export function LessonStageCard({
  stage,
  sources,
  selectedChoice,
  dontKnowSelected,
  onSelectChoice,
  onToggleDontKnow,
  busy,
  answered = false,
  helpMessage,
  onRequestHint,
  onRequestSimpler,
  wrongBanner,
}: Props) {
  const isQuestion = stage.kind === 'question'
  const header = pick(stage.content, 'header')
  const explanation = pick(stage.content, 'explanation')
  const prompt = pick(stage.content, 'prompt')
  // Unfiltered: the submitted choice is a positional index into this array.
  const options = Array.isArray(stage.content.options) ? stage.content.options.map(String) : []
  const summaryText = pick(stage.content, 'text')

  return (
    <Box sx={{ display: 'grid', gap: '12px' }}>
      <Box>
        <Chip variant="origin" icon={STAGE_ICON[stage.kind]}>{stageKindLabel(stage.kind)}</Chip>
      </Box>

      {stage.kind !== 'example' && (header || explanation) && (
        <Card p="16px">
          {header && (
            <MarkdownText component="h2" variant="heading" sx={{ fontSize: 16, mb: explanation ? '8px' : 0 }}>
              {header}
            </MarkdownText>
          )}
          {explanation && <MarkdownText sx={{ fontSize: 14 }}>{explanation}</MarkdownText>}
        </Card>
      )}

      {stage.kind === 'example' && <WorkedExample content={stage.content} />}

      {summaryText && (
        <Card p="16px" surface={tokens.accentPale} sx={{ borderInlineStart: `3px solid ${tokens.accent}` }}>
          <MarkdownText sx={{ fontSize: 14, fontWeight: 700 }}>{summaryText}</MarkdownText>
        </Card>
      )}

      {isQuestion && prompt && (
        <>
          <Card p="16px">
            <MarkdownText sx={{ fontSize: 14, fontWeight: 700 }}>{prompt}</MarkdownText>
          </Card>

          <Box role="radiogroup" aria-label="گزینه‌ها" sx={{ display: 'grid', gap: '8px' }}>
            {options.map((opt, i) => (
              <ChoiceButton
                key={i}
                checked={selectedChoice === i}
                disabled={busy || answered}
                onClick={() => onSelectChoice(i)}
              >
                {/* Not `variant="inline"`: its element allowlist unwraps KaTeX's
                    spans, which prints each formula three times as raw text.
                    `fit-content` keeps a math-only (dir=ltr) option beside the
                    radio instead of drifting to the far edge. */}
                <MarkdownText variant="compact" color="inherit" sx={{ fontSize: 14, width: 'fit-content', maxWidth: '100%' }}>{opt}</MarkdownText>
              </ChoiceButton>
            ))}
            {!answered && (
              <ChoiceButton checked={dontKnowSelected} disabled={busy} onClick={onToggleDontKnow} dashed>
                <Typography component="span" sx={{ fontSize: 14, color: tokens.muted }}>نمی‌دانم</Typography>
              </ChoiceButton>
            )}
          </Box>

          {answered ? (
            <Notice tone="accent" icon="check" role="status">این سؤال را قبلاً جواب داده‌ای.</Notice>
          ) : (
            <Box sx={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '8px' }}>
              <HelpButton icon="flashlight" onClick={onRequestHint} disabled={busy}>راهنمایی</HelpButton>
              <HelpButton icon="book" onClick={onRequestSimpler} disabled={busy}>ساده‌تر توضیح بده</HelpButton>
            </Box>
          )}

          {wrongBanner && (
            <Notice tone="error" icon="target" role="alert">پاسخ درست نبود. دوباره تلاش کن.</Notice>
          )}
          {helpMessage && (
            <Notice tone="accent" icon="flashlight" role="status">
              <MarkdownText variant="compact" color={tokens.accentMuted} sx={{ fontSize: 13 }}>{helpMessage}</MarkdownText>
            </Notice>
          )}
        </>
      )}

      {sources.length > 0 && (
        <Box
          component="details"
          sx={{
            borderRadius: `${radii.md}px`,
            border: `1px solid ${tokens.border}`,
            backgroundColor: tokens.surface,
            '&[open] .ta-sources-chevron': { transform: 'rotate(-90deg)' },
          }}
        >
          <Box
            component="summary"
            sx={{
              display: 'flex',
              alignItems: 'center',
              gap: '8px',
              minHeight: tokens.tap,
              px: '12px',
              cursor: 'pointer',
              listStyle: 'none',
              color: tokens.accentMuted,
              fontSize: 13,
              fontWeight: 700,
              '&::-webkit-details-marker': { display: 'none' },
              '&:focus-visible': { outline: `2px solid ${tokens.accent}`, outlineOffset: 2, borderRadius: `${radii.md}px` },
            }}
          >
            <AppIcon name="book" sx={{ color: tokens.accent, '& svg': { width: iconSize.xs, height: iconSize.xs } }} />
            <Box component="span" sx={{ flex: 1 }}>از کجای کتاب؟</Box>
            <AppIcon
              name="chevron"
              className="ta-sources-chevron"
              sx={{ color: tokens.faint, transition: 'transform .2s', '& svg': { width: iconSize.xs, height: iconSize.xs } }}
            />
          </Box>
          <Box sx={{ display: 'grid', gap: '4px', px: '12px', pb: '12px', borderTop: `1px solid ${tokens.border}`, pt: '8px' }}>
            {sources.map((s) => (
              <Typography key={s.chunk_id} sx={{ fontSize: 12, color: tokens.muted }}>
                {sourceCitationLabel(s)}
              </Typography>
            ))}
          </Box>
        </Box>
      )}
    </Box>
  )
}

// ---- worked example --------------------------------------------------------
/** Problem → solution → final answer, the same shape LessonPage renders. Falls
 * back to the stage's plain string fields when the model used other keys. */
function WorkedExample({ content }: { content: Record<string, unknown> }) {
  const problem = pick(content, 'question', 'problem')
  const steps = pickArray(content, 'solution_steps', 'steps')
  const singleSolution = steps.length === 0 ? pick(content, 'solution_steps', 'solution', 'steps') : ''
  const answer = pick(content, 'final_answer', 'answer')
  const structured = problem || steps.length > 0 || singleSolution || answer

  return (
    <Box sx={{ display: 'grid', gap: '8px' }}>
      <Card p="0" sx={{ overflow: 'hidden' }}>
        {structured ? (
          <>
            {problem && (
              <Box sx={{ p: '12px 16px', backgroundColor: tokens.accentPale, borderBottom: `1px solid ${tokens.border}` }}>
                <Label>صورت مسئله</Label>
                <MarkdownText sx={{ fontSize: 14 }}>{problem}</MarkdownText>
              </Box>
            )}
            {(steps.length > 0 || singleSolution) && (
              <Box sx={{ p: '12px 16px' }}>
                <Label>راه‌حل</Label>
                <Box sx={{ display: 'grid', gap: '8px' }}>
                  {(steps.length > 0 ? steps : [singleSolution]).map((s, i) => (
                    <Box key={i} sx={{ display: 'grid', gridTemplateColumns: '3px 1fr', gap: '12px' }}>
                      <Box sx={{ borderRadius: '99px', backgroundColor: tokens.accentSoft }} />
                      <MarkdownText sx={{ fontSize: 13 }}>{s}</MarkdownText>
                    </Box>
                  ))}
                </Box>
              </Box>
            )}
            {answer && (
              <Box sx={{ p: '12px 16px', backgroundColor: tokens.accent }}>
                <Label color="rgba(255, 255, 255, 0.8)">پاسخ نهایی</Label>
                <MarkdownText color={tokens.accentOn} sx={{ fontSize: 15, fontWeight: 700 }}>{answer}</MarkdownText>
              </Box>
            )}
          </>
        ) : (
          <Box sx={{ p: '16px' }}>
            {Object.values(content).map((value, i) =>
              typeof value === 'string' && value.trim() ? (
                <MarkdownText key={i} sx={{ fontSize: 14 }}>{value}</MarkdownText>
              ) : null,
            )}
          </Box>
        )}
      </Card>
      <Box
        component="button"
        type="button"
        disabled
        sx={{
          justifySelf: 'start',
          fontFamily: 'inherit',
          fontSize: 12,
          fontWeight: 700,
          px: '12px',
          py: '4px',
          borderRadius: '99px',
          border: `1px dashed ${tokens.borderStrong}`,
          backgroundColor: 'transparent',
          color: tokens.faint,
          cursor: 'not-allowed',
        }}
      >
        یک مثال دیگر (به‌زودی)
      </Box>
    </Box>
  )
}

// ---- small pieces ------------------------------------------------------------
function Label({ children, color = tokens.muted }: { children: ReactNode; color?: string }) {
  return <Typography sx={{ fontSize: 12, fontWeight: 700, color, mb: '4px' }}>{children}</Typography>
}

function ChoiceButton({
  checked,
  disabled,
  onClick,
  dashed,
  children,
}: {
  checked: boolean
  disabled: boolean
  onClick: () => void
  dashed?: boolean
  children: ReactNode
}) {
  return (
    <Box
      component="button"
      type="button"
      role="radio"
      aria-checked={checked}
      disabled={disabled}
      onClick={onClick}
      sx={{
        display: 'flex',
        alignItems: 'center',
        gap: '12px',
        minHeight: tokens.tap,
        p: '8px 12px',
        textAlign: 'start',
        border: `${checked ? 1.5 : 1}px ${dashed ? 'dashed' : 'solid'} ${checked ? tokens.accent : dashed ? tokens.borderStrong : tokens.border}`,
        borderRadius: `${radii.md}px`,
        backgroundColor: checked ? tokens.accentPale : tokens.surface,
        color: tokens.fg,
        fontFamily: 'inherit',
        cursor: disabled ? 'default' : 'pointer',
        transition: 'border-color .15s, background-color .15s',
        '&:focus-visible': { outline: `2px solid ${tokens.accent}`, outlineOffset: 2 },
      }}
    >
      <Box
        aria-hidden="true"
        sx={{
          flex: 'none',
          width: iconSize.sm,
          height: iconSize.sm,
          borderRadius: '50%',
          border: `1.5px solid ${checked ? tokens.accent : tokens.neutral5}`,
          display: 'grid',
          placeItems: 'center',
          '&::after': {
            content: '""',
            width: 10,
            height: 10,
            borderRadius: '50%',
            backgroundColor: tokens.accent,
            transform: checked ? 'scale(1)' : 'scale(0)',
            transition: 'transform .15s',
          },
        }}
      />
      <Box sx={{ flex: 1, minWidth: 0 }}>{children}</Box>
    </Box>
  )
}

function HelpButton({ icon, onClick, disabled, children }: { icon: IconName; onClick: () => void; disabled: boolean; children: ReactNode }) {
  return (
    <Box
      component="button"
      type="button"
      onClick={onClick}
      disabled={disabled}
      sx={{
        display: 'inline-flex',
        alignItems: 'center',
        justifyContent: 'center',
        gap: '4px',
        minHeight: tokens.tap,
        px: '8px',
        borderRadius: `${radii.md}px`,
        border: `1px solid ${tokens.border}`,
        backgroundColor: tokens.surface,
        color: tokens.accentMuted,
        fontFamily: 'inherit',
        fontSize: 13,
        fontWeight: 700,
        cursor: disabled ? 'default' : 'pointer',
        '&:focus-visible': { outline: `2px solid ${tokens.accent}`, outlineOffset: 2 },
      }}
    >
      <AppIcon name={icon} sx={{ color: tokens.accent, '& svg': { width: iconSize.xs, height: iconSize.xs } }} />
      {children}
    </Box>
  )
}

function Notice({ tone, icon, role, children }: { tone: 'error' | 'accent'; icon: IconName; role: 'alert' | 'status'; children: ReactNode }) {
  const error = tone === 'error'
  return (
    <Box
      role={role}
      sx={{
        display: 'grid',
        gridTemplateColumns: `${iconSize.sm}px 1fr`,
        gap: '8px',
        alignItems: 'start',
        p: '12px',
        borderRadius: `${radii.md}px`,
        border: `1px solid ${error ? tokens.errorBorder : tokens.border}`,
        backgroundColor: error ? tokens.errorPale : tokens.accentPale,
        color: error ? tokens.error : tokens.accentMuted,
        fontSize: 13,
        fontWeight: error ? 700 : 400,
        lineHeight: 1.8,
      }}
    >
      <AppIcon name={icon} sx={{ mt: '2px', '& svg': { width: iconSize.sm, height: iconSize.sm } }} />
      <Box sx={{ minWidth: 0 }}>{children}</Box>
    </Box>
  )
}

// ---- helpers -------------------------------------------------------------------
/** First non-empty string among `keys` on a loosely-typed stage payload. */
function pick(o: Record<string, unknown>, ...keys: string[]): string {
  for (const k of keys) {
    const v = o[k]
    if (typeof v === 'string' && v.trim()) return v
    if (typeof v === 'number') return String(v)
  }
  return ''
}

/** First array among `keys`, with scalar members coerced to strings. */
function pickArray(o: Record<string, unknown>, ...keys: string[]): string[] {
  for (const k of keys) {
    const v = o[k]
    if (Array.isArray(v)) {
      return v
        .map((x) => (typeof x === 'string' ? x : typeof x === 'number' ? String(x) : ''))
        .filter((x) => x.trim() !== '')
    }
  }
  return []
}
