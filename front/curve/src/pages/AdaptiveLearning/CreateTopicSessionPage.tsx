import { useCallback, useMemo, useState } from 'react'
import { Box, Typography } from '@mui/material'
import { useNavigate } from 'react-router-dom'
import { tokens } from '../../theme/tokens'
import { BackHeader } from '../../shared/components/AppHeader'
import { PrimaryButton, SecondaryButton } from '../../shared/components/Buttons'
import { ErrorState } from '../../shared/components/ErrorState'
import { useAsync } from '../../shared/hooks/useAsync'
import { useDocumentTitle } from '../../shared/hooks/useDocumentTitle'
import { ApiError, errorMessage } from '../../shared/api/client'
import { getCatalog, createSession, skipDiagnostic } from '../../shared/api/adaptiveLearningApi'
import { mapCatalogToBookOptions, chaptersForBook } from '../../shared/api/adaptiveLearningMappers'
import { toFa } from '../../utils/faDigits'
import { ScopeSelector } from './components/ScopeSelector'
import { openPlanRequired, useFeatureLocked } from '../../shared/hooks/useFeatureLock'
import type {
  DeclaredLevel,
  LearningScope,
  SessionGoal,
  TimeBudgetMinutes,
} from '../../shared/types/adaptiveLearning'

const GOAL_OPTIONS: { value: SessionGoal; label: string }[] = [
  { value: 'learn', label: 'یادگیری از پایه' },
  { value: 'remediate', label: 'جبران نقاط ضعف' },
  { value: 'exam_review', label: 'مرور برای امتحان' },
]

const TIME_OPTIONS: TimeBudgetMinutes[] = [30, 60, 90]

const LEVEL_OPTIONS: { value: DeclaredLevel; label: string }[] = [
  { value: 'weak', label: 'ضعیف' },
  { value: 'average', label: 'متوسط' },
  { value: 'strong', label: 'قوی' },
]

/** Step 1 of the adaptive-learning flow: pick book/chapter/topic + goal/time,
 * then either take a diagnostic (primary) or declare a level manually
 * (secondary) before the roadmap generates. */
export function CreateTopicSessionPage() {
  const nav = useNavigate()
  useDocumentTitle('نقشهٔ راه جدید')
  // Reached by URL while outside the plan: say so up front, before the form.
  const locked = useFeatureLocked('adaptive.generate')

  const catalog = useAsync(getCatalog, { fallbackMessage: 'بارگذاری فهرست کتاب‌ها ناموفق بود.' })
  const bookOptions = useMemo(() => (catalog.data ? mapCatalogToBookOptions(catalog.data) : []), [catalog.data])

  const [scope, setScope] = useState<LearningScope>('topic')
  const [bookId, setBookId] = useState('')
  const [chapterId, setChapterId] = useState('')
  const [topicText, setTopicText] = useState('')
  const [goal, setGoal] = useState<SessionGoal>('learn')
  const [time, setTime] = useState<TimeBudgetMinutes>(60)
  const [choosingLevel, setChoosingLevel] = useState(false)
  const [busy, setBusy] = useState(false)
  const [submitError, setSubmitError] = useState<string | null>(null)

  const chapterOptions = useMemo(
    () => (catalog.data && bookId ? chaptersForBook(catalog.data, bookId) : []),
    [catalog.data, bookId],
  )

  const valid = scope === 'topic' && bookId && chapterId && topicText.trim().length > 0

  const createAndGo = useCallback(
    async (after: (sessionId: string) => Promise<void> | void) => {
      if (!valid || busy) return
      setBusy(true)
      setSubmitError(null)
      try {
        const session = await createSession({
          book_id: bookId,
          chapter_id: chapterId,
          topic_id: topicText.trim(),
          goal,
          time_budget_minutes: time,
        })
        await after(session.id)
      } catch (e: unknown) {
        if (e instanceof ApiError && e.code === 'TOPIC_NOT_IN_ROLLOUT') {
          setSubmitError('این موضوع هنوز برای همه فعال نشده. موضوع دیگری را امتحان کن.')
        } else if (e instanceof ApiError && e.code === 'ADAPTIVE_LEARNING_DISABLED') {
          setSubmitError('این قابلیت هنوز فعال نشده است.')
        } else {
          setSubmitError(errorMessage(e, 'ساخت جلسهٔ یادگیری ناموفق بود.'))
        }
      } finally {
        setBusy(false)
      }
    },
    [valid, busy, bookId, chapterId, topicText, goal, time],
  )

  const startDiagnosticFlow = useCallback(
    () => createAndGo((sessionId) => nav(`/app/learn/${sessionId}/diagnostic`)),
    [createAndGo, nav],
  )

  const pickLevel = useCallback(
    (level: DeclaredLevel) =>
      createAndGo(async (sessionId) => {
        await skipDiagnostic(sessionId, { declared_level: level })
        nav(`/app/learn/${sessionId}/roadmap-review`)
      }),
    [createAndGo, nav],
  )

  if (locked) {
    return (
      <Box className="ta-stagger">
        <BackHeader title="نقشهٔ راه جدید" onBack={() => nav('/app/roadmap')} />
        <Box sx={{ textAlign: 'center', mt: '40px', px: 2 }}>
          <Typography sx={{ fontSize: 15, fontWeight: 700, mb: '6px' }}>ساخت نقشهٔ راه شخصی ویژهٔ اشتراک است</Typography>
          <Typography sx={{ color: tokens.muted, fontSize: 12, mb: '16px', lineHeight: 1.9 }}>
            با اشتراک، پاندرابات از روی کتابت یک مسیر قدم‌به‌قدم برایت می‌سازد.
          </Typography>
          <PrimaryButton
            onClick={() => openPlanRequired('adaptive.generate',
              'ساخت نقشهٔ راه شخصی ویژهٔ اشتراک است: پاندرابات از روی کتابت یک مسیر قدم‌به‌قدم برایت می‌سازد.')}
          >
            دیدن پلن‌ها
          </PrimaryButton>
        </Box>
      </Box>
    )
  }

  return (
    <Box className="ta-stagger">
      <BackHeader title="نقشهٔ راه جدید" subtitle="موضوعت را انتخاب کن" onBack={() => nav('/app/roadmap')} />

      {catalog.loading && (
        <Typography sx={{ textAlign: 'center', color: tokens.muted, fontSize: 12, mt: '24px' }}>
          در حال بارگذاری فهرست کتاب‌ها…
        </Typography>
      )}

      {catalog.error && <ErrorState message={catalog.error} onRetry={() => void catalog.reload()} />}

      {catalog.data && (
        <Box sx={{ display: 'grid', gap: '18px' }}>
          <Box>
            <Typography sx={{ fontSize: 12, fontWeight: 800, mb: '8px' }}>محدودهٔ یادگیری</Typography>
            <ScopeSelector value={scope} onChange={setScope} />
          </Box>

          <Box>
            <Typography component="label" htmlFor="al-book" sx={{ fontSize: 12, fontWeight: 800, display: 'block', mb: '6px' }}>
              کتاب
            </Typography>
            <Box
              component="select"
              id="al-book"
              value={bookId}
              onChange={(e) => {
                setBookId((e.target as HTMLSelectElement).value)
                setChapterId('')
              }}
              sx={selectSx}
            >
              <option value="">انتخاب کتاب…</option>
              {bookOptions.map((o) => (
                <option key={o.value} value={o.value}>
                  {o.label}
                </option>
              ))}
            </Box>
          </Box>

          <Box>
            <Typography component="label" htmlFor="al-chapter" sx={{ fontSize: 12, fontWeight: 800, display: 'block', mb: '6px' }}>
              فصل
            </Typography>
            <Box
              component="select"
              id="al-chapter"
              value={chapterId}
              disabled={!bookId}
              onChange={(e) => setChapterId((e.target as HTMLSelectElement).value)}
              sx={selectSx}
            >
              <option value="">{bookId ? 'انتخاب فصل…' : 'اول کتاب را انتخاب کن'}</option>
              {chapterOptions.map((o) => (
                <option key={o.value} value={o.value}>
                  {o.label}
                </option>
              ))}
            </Box>
            {bookId && chapterOptions.length === 0 && (
              <Typography sx={{ fontSize: 11, color: tokens.muted, mt: '6px' }}>
                فصل‌بندی این کتاب هنوز ثبت نشده؛ کتاب دیگری را امتحان کن.
              </Typography>
            )}
          </Box>

          <Box>
            <Typography component="label" htmlFor="al-topic" sx={{ fontSize: 12, fontWeight: 800, display: 'block', mb: '6px' }}>
              موضوع دقیق در این فصل
            </Typography>
            <Box
              component="input"
              id="al-topic"
              placeholder="مثلاً «مشتق تابع مرکب»"
              value={topicText}
              onChange={(e) => setTopicText((e.target as HTMLInputElement).value)}
              sx={{
                width: '100%',
                height: 48,
                border: `1px solid ${tokens.border}`,
                borderRadius: '14px',
                px: '14px',
                fontFamily: 'inherit',
                fontSize: 14,
                color: tokens.fg,
                outline: 'none',
                backgroundColor: tokens.surface,
                boxSizing: 'border-box',
              }}
            />
          </Box>

          <Box>
            <Typography sx={{ fontSize: 12, fontWeight: 800, mb: '8px' }}>هدف</Typography>
            <Box sx={{ display: 'grid', gap: '6px' }}>
              {GOAL_OPTIONS.map((g) => (
                <Chip key={g.value} active={goal === g.value} onClick={() => setGoal(g.value)} label={g.label} />
              ))}
            </Box>
          </Box>

          <Box>
            <Typography sx={{ fontSize: 12, fontWeight: 800, mb: '8px' }}>زمان در دسترس</Typography>
            <Box sx={{ display: 'flex', gap: '6px' }}>
              {TIME_OPTIONS.map((t) => (
                <Chip key={t} active={time === t} onClick={() => setTime(t)} label={`${toFa(t)} دقیقه`} grow />
              ))}
            </Box>
          </Box>

          {submitError && (
            <Typography role="alert" sx={{ fontSize: 12, color: tokens.error1, textAlign: 'center' }}>
              {submitError}
            </Typography>
          )}

          {!choosingLevel && (
            <Box sx={{ display: 'grid', gap: '8px', mt: '4px' }}>
              <PrimaryButton disabled={!valid || busy} onClick={() => void startDiagnosticFlow()}>
                {busy ? 'در حال ساخت…' : 'با آزمون تعیین سطح شروع کن'}
              </PrimaryButton>
              <SecondaryButton disabled={!valid || busy} onClick={() => setChoosingLevel(true)}>
                سطح خودم را می‌دانم
              </SecondaryButton>
            </Box>
          )}

          {choosingLevel && (
            <Box sx={{ display: 'grid', gap: '8px', mt: '4px' }}>
              <Typography sx={{ fontSize: 12, fontWeight: 800 }}>سطح فعلی‌ات در این موضوع چطور است؟</Typography>
              <Box sx={{ display: 'flex', gap: '6px' }}>
                {LEVEL_OPTIONS.map((l) => (
                  <Chip
                    key={l.value}
                    active={false}
                    disabled={busy}
                    onClick={() => void pickLevel(l.value)}
                    label={l.label}
                    grow
                  />
                ))}
              </Box>
              <SecondaryButton disabled={busy} onClick={() => setChoosingLevel(false)}>
                بازگشت
              </SecondaryButton>
            </Box>
          )}
        </Box>
      )}
    </Box>
  )
}

const selectSx = {
  width: '100%',
  height: 48,
  border: `1px solid ${tokens.border}`,
  borderRadius: '14px',
  px: '14px',
  fontFamily: 'inherit',
  fontSize: 13,
  color: tokens.fg,
  backgroundColor: tokens.surface,
  boxSizing: 'border-box' as const,
}

function Chip({
  active,
  onClick,
  label,
  disabled,
  grow,
}: {
  active: boolean
  onClick: () => void
  label: string
  disabled?: boolean
  grow?: boolean
}) {
  return (
    <Box
      component="button"
      type="button"
      role="radio"
      aria-checked={active}
      disabled={disabled}
      onClick={onClick}
      sx={{
        flex: grow ? 1 : 'none',
        px: '14px',
        py: '10px',
        border: '1px solid',
        borderColor: active ? tokens.teal : tokens.border,
        borderRadius: '12px',
        backgroundColor: active ? tokens.aquaPale : tokens.surface,
        color: active ? tokens.accent : tokens.fg,
        fontFamily: 'inherit',
        fontSize: 12,
        fontWeight: 700,
        cursor: disabled ? 'not-allowed' : 'pointer',
        opacity: disabled ? 0.6 : 1,
        '&:focus-visible': { outline: `2px solid ${tokens.teal}`, outlineOffset: 2 },
      }}
    >
      {label}
    </Box>
  )
}
