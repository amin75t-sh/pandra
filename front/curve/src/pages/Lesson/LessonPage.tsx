import { useCallback, useEffect, useState } from 'react'
import { Box, Typography } from '@mui/material'
import { useNavigate, useParams } from 'react-router-dom'
import { tokens } from '../../theme/tokens'
import { BackHeader } from '../../shared/components/AppHeader'
import { Card } from '../../shared/components/Card'
import { PrimaryButton, SecondaryButton } from '../../shared/components/Buttons'
import { SectionTitle } from '../../shared/components/SectionTitle'
import { AppIcon } from '../../shared/icons/AppIcon'
import { toFa } from '../../utils/faDigits'
import {
  getRoadmap,
  hydrateNodeDetail,
  generateLesson,
} from '../../shared/api/roadmapApi'
import type { Lesson, LessonSource } from '../../shared/api/roadmapApi'
import { lessonGroundingNotice } from '../../shared/api/roadmapMappers'
import { ApiError } from '../../shared/api/client'

/**
 * Lesson page — hydrates a pending node if needed, then generates (or fetches a
 * cached) textbook-grounded lesson and renders every section the backend
 * returns: intro, steps, formula, worked example, mistakes, quick check,
 * sources, evidence, next action. Covers loading / empty / retry / rate-limit /
 * retrieval-unavailable / malformed states.
 */
type Phase = 'loading' | 'ready' | 'error'

interface ErrState {
  kind: 'rate_limit' | 'retriever' | 'provider' | 'auth' | 'network' | 'malformed' | 'generic'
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
      default:
        return { kind: 'generic', message: e.message }
    }
  }
  return { kind: 'malformed', message: 'پاسخ سرور نامعتبر بود.' }
}

export function LessonPage() {
  const nav = useNavigate()
  const { id, nodeId } = useParams()
  const [phase, setPhase] = useState<Phase>('loading')
  const [lesson, setLesson] = useState<Lesson | null>(null)
  const [err, setErr] = useState<ErrState | null>(null)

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
        const node = rm.nodes.find((n) => n.id === nodeId || n.node_key === nodeId)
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
                  : 'مشکلی پیش آمد'}
          </Typography>
          <Typography sx={{ color: tokens.muted, fontSize: 12, mb: '16px', maxWidth: 300, mx: 'auto', lineHeight: 1.8 }}>
            {err.message}
          </Typography>
          {err.kind !== 'auth' && <PrimaryButton onClick={() => void load(false)}>تلاش دوباره</PrimaryButton>}
        </Box>
      </Box>
    )
  }

  if (phase === 'loading' || !lesson) {
    return (
      <Box className="ta-stagger">
        <BackHeader title="درس" onBack={() => nav(-1)} />
        <Box sx={{ textAlign: 'center', mt: '48px' }}>
          <Box sx={{ mb: '12px' }}>
            <AppIcon name="book" sx={{ color: tokens.teal, '& svg': { width: 38, height: 38 } }} />
          </Box>
          <Typography sx={{ color: tokens.muted, fontSize: 13 }}>
            در حال ساخت درس از روی کتاب…
          </Typography>
        </Box>
      </Box>
    )
  }

  // ---- ready ---------------------------------------------------------------
  const notice = lessonGroundingNotice(lesson)
  const insufficient = lesson.grounding_status === 'not_enough_rag_context'
  const nextNodeId = lesson.next_action?.next_roadmap_item_id

  return (
    <Box className="ta-stagger">
      <BackHeader title={lesson.title || 'درس'} onBack={() => nav(-1)} />

      {/* grounding notice */}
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
          <AppIcon name="target" sx={{ color: insufficient ? '#e11d48' : '#b45309', '& svg': { width: 18, height: 18 } }} />
          <Typography sx={{ fontSize: 12, lineHeight: 1.8, color: tokens.fg }}>{notice}</Typography>
        </Card>
      )}

      {/* introduction */}
      {lesson.short_intro && (
        <Card p="14px" sx={{ mb: '14px' }}>
          <Typography sx={{ fontSize: 13, lineHeight: 2, color: tokens.fg }}>{lesson.short_intro}</Typography>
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
                  <Box key={i} sx={{ px: '10px', py: '5px', borderRadius: '99px', fontSize: 11, backgroundColor: tokens.aquaSoft, color: tokens.tealDark }}>
                    {q}
                  </Box>
                ))}
              </Box>
            </>
          )}
          <PrimaryButton onClick={() => void load(true)}>ساخت دوبارهٔ درس</PrimaryButton>
        </Card>
      )}

      {/* lesson steps */}
      {lesson.lesson_steps.length > 0 && (
        <>
          <SectionTitle title="گام‌های درس" meta={`${toFa(lesson.lesson_steps.length)} گام`} />
          <Box sx={{ display: 'grid', gap: '10px', mb: '18px' }}>
            {lesson.lesson_steps.map((step) => (
              <Card key={step.step_number} p="14px">
                <Box sx={{ display: 'flex', alignItems: 'center', gap: '8px', mb: '6px' }}>
                  <Box sx={{ width: 24, height: 24, borderRadius: '8px', display: 'grid', placeItems: 'center', backgroundColor: tokens.teal, color: '#fff', fontSize: 12, fontWeight: 800 }}>
                    {toFa(step.step_number)}
                  </Box>
                  <Typography component="h3" sx={{ m: 0, fontSize: 14, fontWeight: 800 }}>
                    {step.header}
                  </Typography>
                </Box>
                <Typography sx={{ fontSize: 13, lineHeight: 2, color: tokens.fg, whiteSpace: 'pre-wrap' }}>
                  {step.explanation}
                </Typography>
              </Card>
            ))}
          </Box>
        </>
      )}

      {/* formula box */}
      {lesson.formula_box && (
        <Card p="14px" sx={{ mb: '14px', backgroundColor: tokens.amberPale, borderColor: tokens.amberBorder }}>
          <Typography sx={{ fontSize: 12, fontWeight: 800, color: '#b45309', mb: '6px' }}>فرمول</Typography>
          <ObjectBlock data={lesson.formula_box} mono />
        </Card>
      )}

      {/* worked example */}
      {lesson.worked_example && (
        <>
          <SectionTitle title="مثال حل‌شده" />
          <Card p="14px" sx={{ mb: '18px' }}>
            <ObjectBlock data={lesson.worked_example} />
          </Card>
        </>
      )}

      {/* common mistakes */}
      {lesson.common_mistakes.length > 0 && (
        <>
          <SectionTitle title="اشتباه‌های رایج" />
          <Box sx={{ display: 'grid', gap: '8px', mb: '18px' }}>
            {lesson.common_mistakes.map((m, i) => (
              <Card key={i} p="12px" sx={{ borderColor: tokens.coralBorder, backgroundColor: tokens.coralPale }}>
                <Typography sx={{ fontSize: 12.5, lineHeight: 1.9, color: tokens.fg }}>{stringifyMistake(m)}</Typography>
              </Card>
            ))}
          </Box>
        </>
      )}

      {/* quick check */}
      {lesson.quick_check && (
        <>
          <SectionTitle title="سنجش سریع" />
          <Card p="14px" sx={{ mb: '18px' }}>
            <ObjectBlock data={lesson.quick_check} />
          </Card>
        </>
      )}

      {/* sources */}
      {lesson.sources.length > 0 && (
        <>
          <SectionTitle title="منابع" meta={`${toFa(lesson.sources.length)} منبع`} />
          <Box sx={{ display: 'grid', gap: '7px', mb: '18px' }}>
            {lesson.sources.map((s, i) => (
              <Box key={i} sx={{ display: 'flex', alignItems: 'center', gap: '8px', p: '9px 11px', borderRadius: '12px', border: `1px solid ${tokens.border}`, backgroundColor: '#fff' }}>
                <AppIcon name="book" sx={{ color: tokens.tealDark, '& svg': { width: 15, height: 15 } }} />
                <Typography sx={{ fontSize: 11.5, color: tokens.navySoft }}>{sourceLabel(s)}</Typography>
              </Box>
            ))}
          </Box>
        </>
      )}

      {/* evidence map */}
      {lesson.evidence_map.length > 0 && (
        <Card p="12px" sx={{ mb: '18px' }}>
          <Typography sx={{ fontSize: 12, fontWeight: 700, mb: '6px' }}>نقشهٔ استناد</Typography>
          {lesson.evidence_map.map((e, i) => (
            <Typography key={i} sx={{ fontSize: 11, color: tokens.muted, lineHeight: 1.9 }}>
              گام {toFa(e.lesson_step_number)} ← {toFa(e.supported_by_chunk_ids.length)} منبع
            </Typography>
          ))}
        </Card>
      )}

      {/* next action */}
      <Box sx={{ display: 'grid', gap: '10px', mt: '6px' }}>
        {nextNodeId && (
          <PrimaryButton
            startIcon={<AppIcon name="focus" sx={{ '& svg': { width: 18, height: 18 } }} />}
            onClick={() => nav(`/app/roadmap/${id}/lesson/${nextNodeId}`)}
          >
            {lesson.next_action?.label || 'مرحلهٔ بعدی'}
          </PrimaryButton>
        )}
        <SecondaryButton startIcon={<AppIcon name="chat" sx={{ '& svg': { width: 18, height: 18 } }} />} onClick={() => nav('/app/tutor')}>
          پرسش از AI Teacher
        </SecondaryButton>
      </Box>
    </Box>
  )
}

// ---- helpers ---------------------------------------------------------------
/** Render a loosely-typed backend object (formula_box / worked_example /
 * quick_check) defensively: primitive entries as key/value rows, arrays as a
 * list. Shapes vary by lesson so we never assume specific keys. */
function ObjectBlock({ data, mono }: { data: Record<string, unknown>; mono?: boolean }) {
  const entries = Object.entries(data).filter(([, v]) => v != null && v !== '')
  if (entries.length === 0) return null
  return (
    <Box sx={{ display: 'grid', gap: '8px' }}>
      {entries.map(([k, v]) => (
        <Box key={k}>
          <Typography sx={{ fontSize: 10.5, color: tokens.muted, mb: '2px' }}>{FIELD_LABEL[k] ?? k}</Typography>
          <Typography
            dir={mono ? 'ltr' : undefined}
            sx={{
              fontSize: 13,
              lineHeight: 1.9,
              color: tokens.fg,
              whiteSpace: 'pre-wrap',
              fontFamily: mono ? 'monospace' : 'inherit',
            }}
          >
            {valueToText(v)}
          </Typography>
        </Box>
      ))}
    </Box>
  )
}

const FIELD_LABEL: Record<string, string> = {
  title: 'عنوان',
  formula: 'فرمول',
  latex: 'فرمول',
  math: 'فرمول',
  description: 'توضیح',
  explanation: 'توضیح',
  variables: 'متغیرها',
  problem: 'صورت مسئله',
  question: 'پرسش',
  options: 'گزینه‌ها',
  answer: 'پاسخ',
  solution: 'راه‌حل',
  steps: 'مراحل',
}

function valueToText(v: unknown): string {
  if (Array.isArray(v)) return v.map((x) => (typeof x === 'object' && x ? JSON.stringify(x) : String(x))).join('\n')
  if (typeof v === 'object' && v) return JSON.stringify(v)
  return String(v)
}

function stringifyMistake(m: unknown): string {
  if (typeof m === 'string') return m
  if (m && typeof m === 'object') {
    const o = m as Record<string, unknown>
    const parts = [o.mistake, o.text, o.why, o.correction].filter((x) => typeof x === 'string')
    if (parts.length) return parts.join(' — ')
    return JSON.stringify(m)
  }
  return String(m)
}

function sourceLabel(s: LessonSource): string {
  const parts: string[] = []
  if (s.book) parts.push(s.book)
  if (s.grade) parts.push(`پایه ${s.grade}`)
  if (s.chapter) parts.push(`فصل ${s.chapter}`)
  if (s.section_title) parts.push(s.section_title)
  if (s.page_start) parts.push(`صفحه ${toFa(s.page_start)}`)
  return parts.join(' · ') || s.chunk_id
}
