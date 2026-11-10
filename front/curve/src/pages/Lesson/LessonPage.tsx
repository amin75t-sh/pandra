import { useCallback, useEffect, useState } from 'react'
import type { ReactNode } from 'react'
import { Box, Typography } from '@mui/material'
import { useNavigate, useParams } from 'react-router-dom'
import { tokens, iconSize } from '../../theme/tokens'
import { BackHeader } from '../../shared/components/AppHeader'
import { Card } from '../../shared/components/Card'
import { PrimaryButton, SecondaryButton } from '../../shared/components/Buttons'
import { useToast } from '../../shared/components/Toast'
import { GeneratingLoader } from '../../shared/components/GeneratingLoader'
import { MarkdownText } from '../../shared/components/MarkdownText'
import { AppIcon } from '../../shared/icons/AppIcon'
import type { IconName } from '../../shared/icons/AppIcon'
import { toFa } from '../../utils/faDigits'
import {
  getRoadmap,
  hydrateNodeDetail,
  generateLesson,
} from '../../shared/api/roadmapApi'
import type { Lesson, LessonSource } from '../../shared/api/roadmapApi'
import { lessonGroundingNotice, LEVEL_LABEL } from '../../shared/api/roadmapMappers'
import { completeLessonNode } from '../../shared/api/progressApi'
import { useUserProgress } from '../../shared/context/ProgressProvider'
import { ApiError } from '../../shared/api/client'
import { useDocumentTitle } from '../../shared/hooks/useDocumentTitle'
import { SubjectIcon } from '../../shared/icons/LineIcon'
import { resolveQuickCheckCorrectIndex } from './quickCheck'
import { refreshBambooBalance, useBambooPrice } from '../../shared/hooks/useBambooBalance'
import { ROADMAP_NODE_FEATURE_KEY } from '../../shared/api/billingMappers'
import { BambooPrice } from '../../shared/components/BambooChip'

/**
 * Lesson page — hydrates a pending node if needed, then generates (or fetches a
 * cached) textbook-grounded lesson and renders each section with a purpose-built
 * component: intro, steps, formula, worked example (problem → solution →
 * answer), common mistakes (✗/✓), an interactive quick-check quiz, and sources.
 * Internal ids and the evidence map are dev-facing and never shown to students.
 */
type Phase = 'loading' | 'ready' | 'error'

interface ErrState {
  kind: 'rate_limit' | 'retriever' | 'provider' | 'auth' | 'network' | 'malformed' | 'locked' | 'generic'
  message: string
}

function classifyError(e: unknown): ErrState {
  if (e instanceof ApiError) {
    switch (e.code) {
      case 'LLM_RATE_LIMITED':
        return { kind: 'rate_limit', message: e.message }
      case 'RETRIEVER_UNAVAILABLE':
        return { kind: 'retriever', message: e.message }
      case 'LLM_PROVIDER_ERROR':
      case 'SCHEMA_VALIDATION_ERROR':
        return { kind: 'provider', message: e.message }
      case 'INVALID_TOKEN':
        return { kind: 'auth', message: 'برای دیدن این درس باید وارد شوی.' }
      case 'NETWORK_ERROR':
        return { kind: 'network', message: e.message }
      case 'STEP_LOCKED':
        return { kind: 'locked', message: e.message }
      default:
        return { kind: 'generic', message: e.message }
    }
  }
  return { kind: 'malformed', message: 'پاسخ سرور نامعتبر بود.' }
}

export function LessonPage() {
  const nav = useNavigate()
  const toast = useToast()
  const { id, nodeId } = useParams()
  const { applyAward } = useUserProgress()
  const [phase, setPhase] = useState<Phase>('loading')
  const [lesson, setLesson] = useState<Lesson | null>(null)
  const [subject, setSubject] = useState<string | null>(null)
  const [err, setErr] = useState<ErrState | null>(null)
  const [completed, setCompleted] = useState(false)
  // The quiz is charged once, when first generated; show its price until then.
  const [hasQuiz, setHasQuiz] = useState(true)
  const quizPrice = useBambooPrice(ROADMAP_NODE_FEATURE_KEY)

  useDocumentTitle(lesson?.title ?? null)

  /** Mark this step done. Resolves to whether it stuck: the next step only
   * unlocks once it has, so moving on waits for a `true`. */
  const markComplete = useCallback(async (): Promise<boolean> => {
    if (!id || !nodeId) return false
    try {
      const res = await completeLessonNode(id, nodeId)
      res.awards.forEach(applyAward)
      setCompleted(true)
      return true
    } catch {
      return false
    }
  }, [id, nodeId, applyAward])

  const load = useCallback(
    async (regenerate = false) => {
      if (!id || !nodeId) {
        setErr({ kind: 'malformed', message: 'آدرس درس نامعتبر است.' })
        setPhase('error')
        return
      }
      setPhase('loading')
      setErr(null)
      try {
        // hydrate a pending node's detail before asking for its lesson
        const rm = await getRoadmap(id)
        setSubject(rm.detected_subject)
        const node = rm.nodes.find((n) => n.id === nodeId || n.node_key === nodeId)
        setCompleted(Boolean(node?.completed))
        setHasQuiz(Boolean(node?.has_quiz))
        const charged = !node?.has_lesson || regenerate
        if (node && node.detail_status === 'pending') {
          await hydrateNodeDetail(id, node.id)
        }
        const data = await generateLesson(id, node?.id ?? nodeId, regenerate)
        if (!data || !data.lesson_id) {
          setErr({ kind: 'malformed', message: 'پاسخ درس ناقص بود.' })
          setPhase('error')
          return
        }
        setLesson(data)
        setPhase('ready')
        if (charged) refreshBambooBalance()
      } catch (e: unknown) {
        setErr(classifyError(e))
        setPhase('error')
      }
    },
    [id, nodeId],
  )

  useEffect(() => {
    void load(false)
  }, [load])

  // ---- error / loading shells ----------------------------------------------
  if (phase === 'error' && err) {
    return (
      <Box className="ta-stagger">
        <BackHeader title="درس" onBack={() => nav(-1)} />
        <Box sx={{ textAlign: 'center', mt: '40px' }}>
          <Box sx={{ mb: '12px' }}>
            <AppIcon
              name={err.kind === 'network' ? 'globe' : 'book'}
              sx={{ color: err.kind === 'rate_limit' ? tokens.amber : tokens.coral, '& svg': { width: 40, height: 40 } }}
            />
          </Box>
          <Typography sx={{ color: tokens.fg, fontSize: 14, fontWeight: 700, mb: '4px' }}>
            {err.kind === 'rate_limit'
              ? 'سرویس شلوغ است'
              : err.kind === 'retriever'
                ? 'محتوای کتاب در دسترس نیست'
                : err.kind === 'auth'
                  ? 'نیاز به ورود'
                  : err.kind === 'locked'
                    ? 'این مرحله هنوز قفل است'
                    : 'مشکلی پیش آمد'}
          </Typography>
          <Typography sx={{ color: tokens.muted, fontSize: 12, mb: '16px', maxWidth: 300, mx: 'auto', lineHeight: 1.8 }}>
            {err.message}
          </Typography>
          {/* A locked step can't be retried open: send the learner back to
              the roadmap, where the current step is. */}
          {err.kind === 'locked' ? (
            <PrimaryButton onClick={() => nav(`/app/roadmap/${id}`, { replace: true })}>برگشت به نقشهٔ راه</PrimaryButton>
          ) : err.kind !== 'auth' && <PrimaryButton onClick={() => void load(false)}>تلاش دوباره</PrimaryButton>}
        </Box>
      </Box>
    )
  }

  if (phase === 'loading' || !lesson) {
    return (
      <Box className="ta-stagger">
        <BackHeader title="درس" onBack={() => nav(-1)} />
        <GeneratingLoader
          title="در حال ساخت درس از روی کتاب"
          subtitle="محتوای این مرحله را از متن کتاب درسی آماده می‌کنم؛ چند لحظه صبر کن."
        />
      </Box>
    )
  }

  // ---- ready ---------------------------------------------------------------
  const notice = lessonGroundingNotice(lesson)
  const insufficient = lesson.grounding_status === 'not_enough_rag_context'
  const nextNodeId = lesson.next_action?.next_roadmap_item_id
  const we = lesson.worked_example
  const qc = lesson.quick_check
  const fb = lesson.formula_box
  const mistakes = lesson.common_mistakes.map(mistakeParts).filter((m) => m.mistake || m.correction)

  return (
    <Box className="ta-stagger" sx={{ pb: '8px' }}>
      <BackHeader
        title={lesson.title
          ? <MarkdownText component="span" variant="inline" color={tokens.accentOn} sx={{ fontSize: 14, fontWeight: 800, lineHeight: 1.45 }}>{lesson.title}</MarkdownText>
          : 'درس'}
        onBack={() => nav(-1)}
      />

      {/* meta chips: subject identity + level + grounded badge */}
      <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: '6px', mb: '14px', m: '0 2px 14px' }}>
        {subject && (
          <Chip tone="teal" leading={<SubjectIcon subject={subject} size={14} strokeWidth={2} />}>
            {subject}
          </Chip>
        )}
        {lesson.student_level && (
          <Chip tone="neutral">{LEVEL_LABEL[lesson.student_level] ?? lesson.student_level}</Chip>
        )}
        {!insufficient && (
          <Chip tone="teal" icon="check">
            برگرفته از کتاب درسی
          </Chip>
        )}
      </Box>

      {/* grounding notice (partial / insufficient coverage) */}
      {notice && (
        <Card
          p="12px"
          sx={{
            mb: '14px',
            borderColor: insufficient ? tokens.coralBorder : tokens.amberBorder,
            backgroundColor: insufficient ? tokens.coralPale : tokens.amberPale,
            display: 'grid',
            gridTemplateColumns: '22px 1fr',
            gap: '9px',
            alignItems: 'start',
          }}
        >
          <AppIcon name="target" sx={{ color: insufficient ? tokens.error1 : tokens.amberText, '& svg': { width: iconSize.sm, height: iconSize.sm } }} />
          <Typography sx={{ fontSize: 12, lineHeight: 1.8, color: tokens.fg }}>{notice}</Typography>
        </Card>
      )}

      {/* introduction — lead paragraph with a teal accent rail */}
      {lesson.short_intro && (
        <Card p="14px" sx={{ mb: '18px', borderInlineStart: `3px solid ${tokens.teal}` }}>
          <MarkdownText sx={{ fontSize: 13.5, lineHeight: 2.1 }}>{lesson.short_intro}</MarkdownText>
        </Card>
      )}

      {/* empty (insufficient) — suggested queries + regenerate */}
      {insufficient && lesson.lesson_steps.length === 0 && (
        <Card p="14px" sx={{ mb: '14px' }}>
          {lesson.suggested_retrieval_queries.length > 0 && (
            <>
              <Typography sx={{ fontSize: 12, fontWeight: 700, mb: '8px' }}>پیشنهاد برای جست‌وجو:</Typography>
              <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: '6px', mb: '12px' }}>
                {lesson.suggested_retrieval_queries.map((q, i) => (
                  <Box key={i} sx={{ px: '10px', py: '5px', borderRadius: '99px', fontSize: 11, backgroundColor: tokens.aquaSoft, color: tokens.accent }}>
                    <MarkdownText variant="inline" color="inherit" sx={{ fontSize: 'inherit' }}>{q}</MarkdownText>
                  </Box>
                ))}
              </Box>
            </>
          )}
          <PrimaryButton onClick={() => void load(true)}>ساخت دوبارهٔ درس</PrimaryButton>
        </Card>
      )}

      {/* lesson steps — connected numbered stepper */}
      {lesson.lesson_steps.length > 0 && (
        <Section icon="book" title="گام‌های درس" meta={`${toFa(lesson.lesson_steps.length)} گام`}>
          <Box sx={{ display: 'grid', gap: '10px' }}>
            {lesson.lesson_steps.map((step) => (
              <Card key={step.step_number} p="14px">
                <Box sx={{ display: 'flex', alignItems: 'center', gap: '9px', mb: '7px' }}>
                  <Box sx={{ flexShrink: 0, width: 26, height: 26, borderRadius: '9px', display: 'grid', placeItems: 'center', backgroundColor: tokens.teal, color: tokens.surface, fontSize: 12.5, fontWeight: 800 }}>
                    {toFa(step.step_number)}
                  </Box>
                  <MarkdownText component="h3" variant="inline" sx={{ m: 0, fontSize: 14, fontWeight: 800 }}>
                    {step.header}
                  </MarkdownText>
                </Box>
                <MarkdownText sx={{ fontSize: 13, lineHeight: 2.05 }}>
                  {step.explanation}
                </MarkdownText>
              </Card>
            ))}
          </Box>
        </Section>
      )}

      {/* formula box */}
      {fb && (
        <Section icon="bolt" title="فرمول کلیدی">
          <Card p="14px" sx={{ backgroundColor: tokens.amberPale, borderColor: tokens.amberBorder }}>
            <KeyValueList data={fb} accent={tokens.amberText} monoValues />
          </Card>
        </Section>
      )}

      {/* worked example — problem → solution steps → final answer */}
      {we && (
        <Section icon="flask" title="مثال حل‌شده">
          <Card p="0" sx={{ overflow: 'hidden' }}>
            {pick(we, 'question', 'problem') && (
              <Box sx={{ p: '13px 14px', borderBottom: `1px solid ${tokens.border}`, backgroundColor: tokens.aquaPale }}>
                <Label>صورت مسئله</Label>
                <Equationish text={pick(we, 'question', 'problem')} />
              </Box>
            )}
            {pickArray(we, 'solution_steps', 'steps').length > 0 && (
              <Box sx={{ p: '13px 14px' }}>
                <Label>راه‌حل</Label>
                <Box sx={{ display: 'grid', gap: '9px', mt: '4px' }}>
                  {pickArray(we, 'solution_steps', 'steps').map((s, i) => (
                    <Box key={i} sx={{ display: 'grid', gridTemplateColumns: '3px 1fr', gap: '10px' }}>
                      <Box sx={{ borderRadius: '99px', backgroundColor: tokens.aquaSoft }} />
                      <Equationish text={s} size={12.5} />
                    </Box>
                  ))}
                </Box>
              </Box>
            )}
            {pick(we, 'final_answer', 'answer') && (
              <Box sx={{ p: '12px 14px', backgroundColor: tokens.teal }}>
                <Typography sx={{ fontSize: 11.5, color: 'rgba(255,255,255,0.8)', mb: '3px', fontWeight: 700 }}>پاسخ نهایی</Typography>
                <MarkdownText variant="inline" color={tokens.accentOn} sx={{ fontSize: 15, fontWeight: 500, textAlign: 'end' }}>
                  {pick(we, 'final_answer', 'answer')}
                </MarkdownText>
              </Box>
            )}
          </Card>
        </Section>
      )}

      {/* common mistakes — ✗ mistake / ✓ correction */}
      {mistakes.length > 0 && (
        <Section icon="target" title="اشتباه‌های رایج">
          <Box sx={{ display: 'grid', gap: '9px' }}>
            {mistakes.map((m, i) => (
              <Card key={i} p="12px">
                {m.mistake && (
                  <Box sx={{ display: 'grid', gridTemplateColumns: '18px 1fr', gap: '8px', alignItems: 'start' }}>
                    <Box sx={{ mt: '1px', color: tokens.coral, fontWeight: 900, fontSize: 15, lineHeight: 1 }}>✗</Box>
                    <MarkdownText variant="compact" sx={{ fontSize: 12.5, lineHeight: 1.95 }}>{m.mistake}</MarkdownText>
                  </Box>
                )}
                {m.correction && (
                  <Box sx={{ display: 'grid', gridTemplateColumns: '18px 1fr', gap: '8px', alignItems: 'start', mt: m.mistake ? '8px' : 0, pt: m.mistake ? '8px' : 0, borderTop: m.mistake ? `1px solid ${tokens.border}` : 'none' }}>
                    <Box sx={{ mt: '1px', color: tokens.teal, fontWeight: 900, fontSize: 15, lineHeight: 1 }}>✓</Box>
                    <MarkdownText variant="compact" color={tokens.navySoft} sx={{ fontSize: 12.5, lineHeight: 1.95 }}>{m.correction}</MarkdownText>
                  </Box>
                )}
              </Card>
            ))}
          </Box>
        </Section>
      )}

      {/* quick check — interactive quiz */}
      {qc && pickArray(qc, 'options').length > 0 && (
        <Section icon="check" title="سنجش سریع">
          <QuickCheck data={qc} />
        </Section>
      )}

      {/* sources — clean, no internal ids */}
      {lesson.sources.length > 0 && (
        <Section icon="book" title="منابع" meta={`${toFa(lesson.sources.length)} منبع`}>
          <Box sx={{ display: 'grid', gap: '7px' }}>
            {lesson.sources.map((s, i) => (
              <Box key={i} sx={{ display: 'flex', alignItems: 'center', gap: '8px', p: '9px 11px', borderRadius: '12px', border: `1px solid ${tokens.border}`, backgroundColor: tokens.surface }}>
                <AppIcon name="book" sx={{ color: tokens.accent, '& svg': { width: 15, height: 15 } }} />
                <Typography sx={{ fontSize: 11.5, color: tokens.navySoft }}>{sourceLabel(s)}</Typography>
              </Box>
            ))}
          </Box>
        </Section>
      )}

      {/* next action */}
      <Box sx={{ display: 'grid', gap: '10px', mt: '20px' }}>
        {nextNodeId && (
          <PrimaryButton
            startIcon={<AppIcon name="focus" sx={{ '& svg': { width: iconSize.sm, height: iconSize.sm } }} />}
            // Moving on finishes this step, which is what unlocks the next one.
            onClick={async () => {
              if (!completed && !(await markComplete())) {
                toast.show('ثبت پایان این درس ناموفق بود؛ دوباره بزن.')
                return
              }
              nav(`/app/roadmap/${id}/lesson/${nextNodeId}`)
            }}
          >
            {lesson.next_action?.label
              ? <MarkdownText component="span" variant="inline" color="inherit" sx={{ fontSize: 'inherit', fontWeight: 'inherit' }}>{lesson.next_action.label}</MarkdownText>
              : 'مرحلهٔ بعدی'}
          </PrimaryButton>
        )}
        <PrimaryButton
          startIcon={<AppIcon name="check" sx={{ '& svg': { width: iconSize.sm, height: iconSize.sm } }} />}
          disabled={completed}
          onClick={() => void markComplete()}
        >
          {completed ? 'این درس را کامل کردی' : 'درس را کامل کردم'}
        </PrimaryButton>
        <SecondaryButton
          startIcon={<AppIcon name="target" sx={{ '& svg': { width: iconSize.sm, height: iconSize.sm } }} />}
          onClick={() => nav(`/app/quiz?roadmap=${id}&node=${nodeId}`)}
        >
          آزمون این مرحله
          {!hasQuiz && quizPrice != null && (
            <Box component="span" sx={{ ms: '6px', display: 'inline-flex' }}><BambooPrice amount={quizPrice} /></Box>
          )}
        </SecondaryButton>
        <SecondaryButton startIcon={<AppIcon name="chat" sx={{ '& svg': { width: iconSize.sm, height: iconSize.sm } }} />} onClick={() => nav('/app/tutor')}>
          پرسش از پاندرابات
        </SecondaryButton>
      </Box>
    </Box>
  )
}

// ---- section scaffold ------------------------------------------------------
/** Icon-anchored section heading + body. Gives each block a scannable anchor
 * without the bare repeated-heading feel. */
function Section({ icon, title, meta, children }: { icon: IconName; title: string; meta?: ReactNode; children: ReactNode }) {
  return (
    <Box sx={{ mb: '20px' }}>
      <Box sx={{ display: 'flex', alignItems: 'center', gap: '7px', m: '0 2px 11px' }}>
        <AppIcon name={icon} sx={{ color: tokens.accent, '& svg': { width: 16, height: 16 } }} />
        <Typography component="h2" sx={{ m: 0, fontSize: 15, fontWeight: 700, letterSpacing: '-0.02em', flex: 1 }}>
          {title}
        </Typography>
        {meta && <Typography component="span" sx={{ color: tokens.muted, fontSize: 11 }}>{meta}</Typography>}
      </Box>
      {children}
    </Box>
  )
}

function Label({ children }: { children: ReactNode }) {
  return (
    <Typography sx={{ fontSize: 11.5, fontWeight: 700, color: tokens.muted, mb: '5px', letterSpacing: '0.02em' }}>
      {children}
    </Typography>
  )
}

function Chip({ children, tone, icon, leading }: { children: ReactNode; tone: 'teal' | 'neutral'; icon?: IconName; leading?: ReactNode }) {
  const teal = tone === 'teal'
  return (
    <Box sx={{ display: 'inline-flex', alignItems: 'center', gap: '4px', px: '9px', height: 24, borderRadius: '99px', fontSize: 11.5, fontWeight: 700, backgroundColor: teal ? tokens.aquaSoft : tokens.aquaPale, color: teal ? tokens.accent : tokens.navySoft }}>
      {leading}
      {icon && <AppIcon name={icon} sx={{ color: 'inherit', '& svg': { width: 12, height: 12 } }} />}
      {children}
    </Box>
  )
}

/** Text that may mix Persian prose with chemistry/math equations. dir="auto"
 * lets each visual line resolve its own direction so arrows/subscripts read
 * correctly without us having to parse the equation out. */
function Equationish({ text, size = 13 }: { text: string; size?: number }) {
  return (
    <MarkdownText sx={{ fontSize: size, lineHeight: 2 }}>
      {text}
    </MarkdownText>
  )
}

// ---- interactive quick-check ----------------------------------------------
function QuickCheck({ data }: { data: Record<string, unknown> }) {
  const [picked, setPicked] = useState<number | null>(null)
  const question = pick(data, 'question')
  const options = pickArray(data, 'options')
  const explanation = pick(data, 'explanation')
  const correctIdx = resolveQuickCheckCorrectIndex(data, options)
  const answered = picked !== null

  return (
    <Card p="14px">
      {question && (
        <MarkdownText sx={{ fontSize: 13.5, fontWeight: 700, lineHeight: 2, mb: '11px' }}>
          {question}
        </MarkdownText>
      )}
      <Box sx={{ display: 'grid', gap: '8px' }}>
        {options.map((opt, i) => {
          const isCorrect = i === correctIdx
          const isPicked = i === picked
          // after answering: correct -> teal, wrongly-picked -> coral, rest -> muted
          const show = answered && (isCorrect || isPicked)
          const bg = !answered ? tokens.surface : isCorrect ? tokens.aquaPale : isPicked ? tokens.coralPale : tokens.surface
          const bd = !answered ? tokens.border : isCorrect ? tokens.teal : isPicked ? tokens.coral : tokens.border
          return (
            <Box
              key={i}
              component="button"
              type="button"
              disabled={answered}
              onClick={() => setPicked(i)}
              sx={{
                textAlign: 'start',
                display: 'flex',
                alignItems: 'center',
                gap: '9px',
                p: '11px 12px',
                borderRadius: '13px',
                border: `1.5px solid ${bd}`,
                backgroundColor: bg,
                color: tokens.fg,
                cursor: answered ? 'default' : 'pointer',
                font: 'inherit',
                transition: 'border-color .15s, background-color .15s',
              }}
            >
              <MarkdownText variant="compact" color="inherit" sx={{ flex: 1, fontSize: 12.5, lineHeight: 1.7, fontWeight: show ? 700 : 500 }}>
                {opt}
              </MarkdownText>
              {show && (
                <AppIcon
                  name={isCorrect ? 'check' : 'plus'}
                  sx={{ flexShrink: 0, color: isCorrect ? tokens.teal : tokens.coral, transform: isCorrect ? 'none' : 'rotate(45deg)', '& svg': { width: 16, height: 16 } }}
                />
              )}
            </Box>
          )
        })}
      </Box>

      {answered && (
        <Box sx={{ mt: '11px' }}>
          <Box
            sx={{
              display: 'inline-flex',
              alignItems: 'center',
              gap: '5px',
              px: '10px',
              height: 26,
              borderRadius: '99px',
              fontSize: 11,
              fontWeight: 700,
              backgroundColor: picked === correctIdx ? tokens.aquaSoft : tokens.coralSoft,
              color: picked === correctIdx ? tokens.accent : tokens.error1,
            }}
          >
            {picked === correctIdx ? 'آفرین! درست بود' : 'پاسخ درست را ببین'}
          </Box>
          {explanation && (
            <MarkdownText variant="compact" color={tokens.navySoft} sx={{ fontSize: 12.5, lineHeight: 2, mt: '9px' }}>
              {explanation}
            </MarkdownText>
          )}
          <Box
            component="button"
            type="button"
            onClick={() => setPicked(null)}
            sx={{ mt: '10px', font: 'inherit', border: 'none', background: 'none', color: tokens.accent, fontSize: 11.5, fontWeight: 700, cursor: 'pointer', p: 0 }}
          >
            تلاش دوباره
          </Box>
        </Box>
      )}
    </Card>
  )
}

// ---- loosely-typed formula box --------------------------------------------
/** Renders a formula object's known fields as labelled rows; unknown scalar
 * fields fall through with a humanised label. Non-scalars are skipped (we never
 * dump JSON or internal id arrays at the student). */
function KeyValueList({ data, accent, monoValues }: { data: Record<string, unknown>; accent: string; monoValues?: boolean }) {
  const rows = Object.entries(data).filter(
    ([k, v]) => !HIDDEN_KEYS.has(k) && (typeof v === 'string' || typeof v === 'number') && String(v).trim() !== '',
  )
  if (rows.length === 0) return null
  return (
    <Box sx={{ display: 'grid', gap: '9px' }}>
      {rows.map(([k, v]) => (
        <Box key={k}>
          <Typography sx={{ fontSize: 11.5, fontWeight: 700, color: accent, mb: '2px' }}>{FIELD_LABEL[k] ?? k}</Typography>
          <MarkdownText sx={{ fontSize: 13.5, lineHeight: 1.9, fontFamily: monoValues ? 'ui-monospace, monospace' : 'inherit', textAlign: monoValues ? 'end' : 'start' }}>
            {String(v)}
          </MarkdownText>
        </Box>
      ))}
    </Box>
  )
}

// ---- helpers ---------------------------------------------------------------
/** Keys that are internal plumbing and must never be shown to a student. */
const HIDDEN_KEYS = new Set([
  'source_chunk_ids', 'chunk_ids', 'chunk_id', 'supported_by_chunk_ids',
  'correct_option', 'correct_answer',
])

const FIELD_LABEL: Record<string, string> = {
  title: 'عنوان',
  formula: 'فرمول',
  latex: 'فرمول',
  math: 'فرمول',
  description: 'توضیح',
  explanation: 'توضیح',
  variables: 'متغیرها',
  note: 'یادداشت',
}

/** First non-empty string among `keys` on a loosely-typed object. */
function pick(o: Record<string, unknown>, ...keys: string[]): string {
  for (const k of keys) {
    const v = o[k]
    if (typeof v === 'string' && v.trim()) return v
    if (typeof v === 'number') return String(v)
  }
  return ''
}

/** First array-of-strings among `keys` (coerces scalar members to string). */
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

/** Normalise a common-mistake entry (string or {mistake, correction, …}) into a
 * mistake/correction pair. */
function mistakeParts(m: unknown): { mistake: string; correction: string } {
  if (typeof m === 'string') return { mistake: m, correction: '' }
  if (m && typeof m === 'object') {
    const o = m as Record<string, unknown>
    const s = (...keys: string[]) => {
      for (const k of keys) if (typeof o[k] === 'string' && (o[k] as string).trim()) return o[k] as string
      return ''
    }
    return { mistake: s('mistake', 'text', 'why', 'error'), correction: s('correction', 'fix', 'correct') }
  }
  return { mistake: '', correction: '' }
}

function sourceLabel(s: LessonSource): string {
  const parts: string[] = []
  if (s.book) parts.push(s.book)
  if (s.grade) parts.push(`پایه ${s.grade}`)
  if (s.section_title) parts.push(`«${s.section_title}»`)
  if (s.page_start) parts.push(`صفحهٔ ${toFa(s.page_start)}`)
  return parts.join('، ') || 'کتاب درسی'
}
