import { useEffect, useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { Box, Typography } from '@mui/material'
import { ApiError } from '../../../shared/api/client'
import { billingApi } from '../../../shared/api/billingApi'
import {
  reportQuestion, saveGrades, type AttemptQuestion, type FinalExamAttempt, type ReportReason, type SelfGrade,
} from '../../../shared/api/finalExamApi'
import {
  GRADE_LABELS, faScore, firstUngraded, gradeScore, mistakesOf, refLabel,
} from '../../../shared/api/finalExamMappers'
import { MarkdownText } from '../../../shared/components/MarkdownText'
import { tokens } from '../../../theme/tokens'
import { toFa } from '../../../utils/faDigits'
import { AuthedImage } from './AuthedImage'
import { ReportSheet } from './ReportSheet'
import { TONES, iconBtnSx, type Tone } from './tones'
import { FootBar, Icon, OutlineButton, Panda, ScreenBar, Sheet, SheetHead, SolidButton } from './ui'
import { SubjectIcon } from '../../../shared/icons/LineIcon'

const message = (e: unknown) => (e instanceof ApiError ? e.message : 'خطایی رخ داد. دوباره تلاش کن.')

const GRADE_TONE: Record<SelfGrade, Tone> = { full: 'success', half: 'warning', zero: 'error' }

/** After «پایان»: the summary timeline (done → grade your answers → learn the
 * mistakes with the panda) and the one-question grading view. `?q=<index>`
 * picks the question, so the browser's back button walks the same way. */
export function ExamReviewView({ attempt, onChange }: { attempt: FinalExamAttempt; onChange: (a: FinalExamAttempt) => void }) {
  const nav = useNavigate()
  const [params, setParams] = useSearchParams()
  const raw = params.get('q')
  const index = raw === null ? null : Math.min(Math.max(0, Number(raw) || 0), attempt.questions.length - 1)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [exitOpen, setExitOpen] = useState(false)
  // «یادم بده · هر پیام N بامبو»: the tutor's own price, when the plan pays in bamboo
  const [msgPrice, setMsgPrice] = useState<number | null>(null)
  useEffect(() => {
    billingApi.getMe().then((me) => setMsgPrice(me.features['tutor.message']?.credit_price ?? null)).catch(() => {})
  }, [])

  const show = (i: number | null) => {
    setError(null)
    setParams(i === null ? {} : { q: String(i) }, { replace: index !== null && i !== null })
    window.scrollTo({ top: 0 })
  }
  const chat = (qid?: string) => nav(`/app/final-exams/attempts/${attempt.id}/chat${qid ? `/${qid}` : ''}`)

  const grade = async (q: AttemptQuestion, g: SelfGrade) => {
    // optimistic, so a tap answers at once; the server's view replaces it
    const optimistic = { ...attempt, questions: attempt.questions.map((x) => (x.id === q.id ? { ...x, selfGrade: g, selfScore: gradeScore(g, x.maxScore) } : x)) }
    onChange(optimistic)
    setBusy(true); setError(null)
    try { onChange(await saveGrades(attempt.id, { [q.id]: g })) } catch (e) { onChange(attempt); setError(message(e)) } finally { setBusy(false) }
  }

  const visible = attempt.questions.filter((q) => !q.underReview)
  const graded = visible.filter((q) => q.selfGrade !== null).length
  const ungraded = firstUngraded(attempt)
  const mistakes = mistakesOf(attempt)
  const firstUnreviewed = mistakes.find((m) => !attempt.reviewed.includes(m.id))


  const exitSheet = (
    <Sheet open={exitOpen} onClose={() => setExitOpen(false)} label="خروج">
      <SheetHead title="تصحیح رو نیمه‌کاره می‌ذاری؟" sub="نمره‌هایی که زدی ذخیره می‌شه و بعداً می‌تونی بقیه رو تصحیح کنی." />
      <Box sx={{ display: 'flex', gap: '10px' }}>
        <OutlineButton onClick={() => setExitOpen(false)} sx={{ flex: 1, fontSize: 14 }}>بمون</OutlineButton>
        <SolidButton onClick={() => nav('/app/final-exams')} sx={{ flex: 1, fontSize: 14 }}>خروج</SolidButton>
      </Box>
    </Sheet>
  )

  if (index === null) {
    return (
      <>
        <ScreenBar>
          <Box sx={{ display: 'flex', alignItems: 'center', gap: '6px', p: '6px 8px' }}>
            <Box component="button" type="button" aria-label="خروج" onClick={() => setExitOpen(true)} sx={iconBtnSx}><Icon name="close" size={22} /></Box>
            <Box sx={{ flex: 1, minWidth: 0 }}>
              <Typography component="h1" sx={{ m: 0, fontSize: 14, fontWeight: 800, color: tokens.fg }}>{attempt.titleFa} — {attempt.sessionLabel}</Typography>
              <Typography sx={{ fontSize: 12, color: tokens.muted }}>نتیجه و تصحیح</Typography>
            </Box>
            <Box sx={{ color: tokens.accent, display: 'flex', px: '8px' }}><SubjectIcon subject={attempt.subject} size={24} /></Box>
          </Box>
        </ScreenBar>

        <Box component="main" sx={{ flex: 1, display: 'flex', flexDirection: 'column' }}>
          <Box component="section" sx={{ bgcolor: tokens.primary2, borderRadius: '0 0 32px 32px', p: '16px 20px 22px', display: 'flex', alignItems: 'flex-end', gap: '10px' }}>
            <Panda kind="hero" size={116} />
            <Box sx={{ flex: 1, bgcolor: tokens.surface, color: tokens.fg, borderRadius: '20px 20px 20px 6px', p: '12px 14px', mb: '14px' }}>
              <Typography component="h2" sx={{ m: '0 0 2px', fontSize: 17, fontWeight: 900 }}>
                {ungraded >= 0 ? 'تمومش کردی!' : `نمره‌ت: ${faScore(attempt.totalScore)} از ${faScore(attempt.maxTotal)}`}
              </Typography>
              <Typography sx={{ fontSize: 14, lineHeight: 1.8 }}>
                {ungraded >= 0
                  ? 'حالا بیا جواب‌هات رو با پاسخ رسمی چک کنیم، بعد اشتباه‌ها رو با هم یاد می‌گیریم.'
                  : mistakes.length ? 'آفرین! حالا اشتباه‌ها رو با هم مرور کنیم که توی نهایی تکرار نشن.' : 'آفرین! همه رو درست جواب دادی.'}
              </Typography>
            </Box>
          </Box>

          <Box component="ol" sx={{ listStyle: 'none', m: 0, p: '22px 20px 24px', display: 'flex', flexDirection: 'column' }}>
            <Step n="done" line>
              <Typography component="span" sx={{ fontSize: 15, fontWeight: 800, color: tokens.muted }}>امتحان رو دادی</Typography>
              <Typography component="span" sx={{ fontSize: 12, color: tokens.muted }}>{attempt.titleFa} — {attempt.sessionLabel} · زمانش به تمرکز امروزت اضافه شد</Typography>
            </Step>

            <Step n="۲" line strong={ungraded >= 0}>
              <Typography component="span" sx={{ fontSize: 17, fontWeight: 900, color: tokens.fg }}>جواب‌هات رو تصحیح کن</Typography>
              <Typography component="span" sx={{ fontSize: 13, color: tokens.muted, lineHeight: 1.7 }}>با پاسخ رسمی مقایسه کن و بگو درست بود، نصفه یا غلط.</Typography>
              <Box role="list" aria-label={`${toFa(graded)} از ${toFa(visible.length)} سؤال تصحیح شده`} sx={{ display: 'flex', flexWrap: 'wrap', gap: '5px', mt: '8px' }}>
                {visible.map((q) => (
                  <Box key={q.id} role="listitem" aria-label={`سؤال ${toFa(q.label)}، ${q.selfGrade ? GRADE_LABELS[q.selfGrade] : 'تصحیح‌نشده'}`}
                    sx={{ width: 14, height: 14, borderRadius: '7px', bgcolor: q.selfGrade ? TONES[GRADE_TONE[q.selfGrade]].border : tokens.borderStrong }} />
                ))}
              </Box>
              <Typography component="span" sx={{ fontSize: 12, color: tokens.muted, mt: '6px' }}>{toFa(graded)} از {toFa(visible.length)} سؤال تصحیح شده</Typography>
              {ungraded >= 0 && (
                <Box sx={{ mt: '10px' }}>
                  <SolidButton onClick={() => show(ungraded)} sx={{ width: '100%' }}><Icon name="check" size={18} />{graded ? `ادامه‌ی تصحیح از سؤال ${toFa(attempt.questions[ungraded].label)}` : 'شروع تصحیح'}</SolidButton>
                </Box>
              )}
            </Step>

            <Step n="۳" accent>
              <Typography component="span" sx={{ fontSize: 17, fontWeight: 900, color: tokens.fg }}>اشتباه‌ها رو با پاندا یاد بگیر</Typography>
              <Typography component="span" sx={{ fontSize: 13, color: tokens.muted, lineHeight: 1.7 }}>
                {mistakes.length
                  ? `تا الان ${toFa(mistakes.length)} سؤال رو کامل بلد نبودی${ungraded >= 0 ? '. هر چی بیشتر تصحیح کنی، این لیست کامل‌تر می‌شه.' : '.'}`
                  : ungraded >= 0 ? 'بعد از تصحیح، سؤال‌هایی که کامل بلد نبودی اینجا میان.' : 'اشتباهی نداشتی.'}
              </Typography>
              {mistakes.length > 0 && (
                <Box sx={{ display: 'flex', flexDirection: 'column', gap: '8px', mt: '10px' }}>
                  <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: '6px' }}>
                    {mistakes.map((m) => {
                      const done = attempt.reviewed.includes(m.id)
                      return (
                        <Box key={m.id} component="button" type="button" onClick={() => show(attempt.questions.indexOf(m))}
                          sx={{ minHeight: 36, px: '10px', border: 'none', borderRadius: '10px', bgcolor: tokens.surface, boxShadow: '0 1px 3px rgba(31,42,38,0.1)', fontFamily: 'inherit', fontSize: 13, fontWeight: 700, color: tokens.fg, cursor: 'pointer', display: 'flex', alignItems: 'center', gap: '6px' }}>
                          سؤال {toFa(m.label)}
                          <GradeTag grade={done ? null : m.selfGrade} />
                        </Box>
                      )
                    })}
                  </Box>
                  {firstUnreviewed
                    ? <SolidButton onClick={() => chat(firstUnreviewed.id)} sx={{ bgcolor: tokens.warningLight, color: '#1F2A26', fontWeight: 900 }}><Icon name="target" size={20} />بریم با پاندا مرورشون کنیم</SolidButton>
                    : <Typography sx={{ fontSize: 13, color: tokens.accentStrong, fontWeight: 700 }}>همه‌ی اشتباه‌ها رو مرور کردی.</Typography>}
                </Box>
              )}
            </Step>
          </Box>
        </Box>

        <FootBar>
          <OutlineButton onClick={() => nav('/app/final-exams')} sx={{ width: '100%' }}>برگشت به امتحان‌ها</OutlineButton>
        </FootBar>
        {exitSheet}
      </>
    )
  }

  const q = attempt.questions[index]
  const last = index === attempt.questions.length - 1
  const wrong = q.selfGrade === 'zero' || q.selfGrade === 'half'
  return (
    <>
      <ScreenBar>
        <Box sx={{ display: 'flex', alignItems: 'center', gap: '6px', p: '6px 8px' }}>
          <Box component="button" type="button" aria-label="خروج" onClick={() => setExitOpen(true)} sx={iconBtnSx}><Icon name="close" size={22} /></Box>
          <Box sx={{ flex: 1, minWidth: 0 }}>
            <Typography component="h1" sx={{ m: 0, fontSize: 14, fontWeight: 800, color: tokens.fg }}>{attempt.titleFa} — {attempt.sessionLabel}</Typography>
            <Typography sx={{ fontSize: 12, color: tokens.muted }}>تصحیح · سؤال {toFa(index + 1)} از {toFa(attempt.questions.length)}</Typography>
          </Box>
          <OutlineButton onClick={() => show(null)} sx={{ minHeight: 44, borderRadius: '12px', fontSize: 13, fontWeight: 800, px: '12px', color: tokens.accentStrong }}>
            {faScore(attempt.totalScore)}<Box component="span" sx={{ fontSize: 11, fontWeight: 500, color: tokens.muted }}>از {faScore(attempt.maxTotal)}</Box>
          </OutlineButton>
        </Box>
        <Box sx={{ height: 4, bgcolor: tokens.surfaceSunk }}>
          <Box sx={{ height: '100%', bgcolor: tokens.accent, width: `${Math.round(((index + 1) / attempt.questions.length) * 100)}%` }} />
        </Box>
        <Box component="nav" aria-label="سؤال‌ها" sx={{ display: 'flex', gap: '6px', p: '10px 12px', overflowX: 'auto' }}>
          {attempt.questions.map((x, i) => {
            const cur = i === index
            const t = x.selfGrade ? TONES[GRADE_TONE[x.selfGrade]] : null
            return (
              <Box key={x.id} component="button" type="button" onClick={() => show(i)} aria-current={cur ? 'step' : undefined}
                aria-label={`سؤال ${toFa(x.label)}${x.selfGrade ? `، ${GRADE_LABELS[x.selfGrade]}` : ''}`}
                sx={{
                  flexShrink: 0, width: 38, height: 38, borderRadius: '19px', fontFamily: 'inherit', fontSize: 13, fontWeight: 700, cursor: 'pointer',
                  bgcolor: cur && !t ? tokens.accentStrong : t ? t.bg : tokens.surface,
                  color: cur && !t ? tokens.accentOn : t ? t.fg : tokens.fg,
                  border: `${cur ? '2.5px' : '1.5px'} solid ${cur ? tokens.accentStrong : t ? t.border : tokens.borderStrong}`,
                }}>
                {toFa(x.label)}
              </Box>
            )
          })}
        </Box>
      </ScreenBar>

      <Box component="main" sx={{ flex: 1, p: '14px 16px', display: 'flex', flexDirection: 'column', gap: '12px' }}>
        <Box component="article" sx={{ bgcolor: tokens.surface, border: `1px solid ${tokens.border}`, borderRadius: '20px', p: '16px', display: 'flex', flexDirection: 'column', gap: '14px', minWidth: 0 }}>
          <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
            <Typography component="h2" sx={{ m: 0, fontSize: 16, fontWeight: 800 }}>سؤال {toFa(q.label)}</Typography>
            <Box component="span" sx={{ fontSize: 12, fontWeight: 700, color: tokens.muted, bgcolor: tokens.surfaceSunk, borderRadius: '8px', p: '3px 8px' }}>بارم {faScore(q.maxScore)}</Box>
          </Box>
          {q.underReview
            ? <Typography sx={{ fontSize: 13, color: tokens.muted }}>این سؤال به خاطر گزارش اشتباه در حال بررسی است؛ از نمره‌ات حذف شده.</Typography>
            : (
              <>
                <Box sx={{ overflowX: 'auto', maxWidth: '100%' }}><MarkdownText sx={{ fontSize: 19, lineHeight: 2.1 }}>{q.bodyMd}</MarkdownText></Box>
                {q.figures.map((f, k) => <AuthedImage key={f} path={f} alt={`شکل ${toFa(k + 1)} سؤال ${toFa(q.label)}`} />)}
              </>
            )}
        </Box>

        {!q.underReview && q.answer && (
          <>
            <AnswerSection q={q} />

            <Box component="section" aria-label="تصحیح" sx={{ bgcolor: tokens.surface, border: `1px solid ${tokens.border}`, borderRadius: '20px', p: '14px', display: 'flex', flexDirection: 'column', gap: '10px' }}>
              <StepLabel n="۲">جوابت چطور بود؟</StepLabel>
              <Box role="radiogroup" aria-label="تصحیح" sx={{ display: 'grid', gridTemplateColumns: 'repeat(3, minmax(0, 1fr))', gap: '8px' }}>
                {(['full', 'half', 'zero'] as SelfGrade[]).map((g) => {
                  const on = q.selfGrade === g
                  const t = TONES[GRADE_TONE[g]]
                  return (
                    <Box key={g} component="button" type="button" role="radio" aria-checked={on} onClick={() => grade(q, g)}
                      sx={{
                        minHeight: 56, borderRadius: '14px', fontFamily: 'inherit', cursor: 'pointer',
                        display: 'flex', flexDirection: 'column', alignItems: 'center', justifyContent: 'center',
                        ...(on ? { bgcolor: t.bg, border: `2px solid ${t.border}`, color: t.fg } : { bgcolor: tokens.surface, border: `2px solid ${tokens.border}`, color: tokens.fg }),
                      }}>
                      <Typography component="span" sx={{ fontSize: 14, fontWeight: 800 }}>{GRADE_LABELS[g]}</Typography>
                      <Typography component="span" sx={{ fontSize: 11 }}>{faScore(gradeScore(g, q.maxScore))} نمره</Typography>
                    </Box>
                  )
                })}
              </Box>
              {error && <Typography role="alert" sx={{ color: tokens.error, fontSize: 13 }}>{error}</Typography>}
            </Box>

            {wrong ? (
              <Box component="section" aria-label="یادگیری" sx={{ bgcolor: tokens.warningSoft, border: `1.5px solid ${tokens.warning}`, borderRadius: '20px', p: '14px', display: 'flex', flexDirection: 'column', gap: '10px' }}>
                <Box sx={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
                  <Panda size={44} />
                  <Box sx={{ flex: 1 }}>
                    <Typography sx={{ fontSize: 14, fontWeight: 800, color: tokens.fg }}>{q.selfGrade === 'zero' ? 'غلط شد؟ بیا با پاندا یادش بگیر' : 'نصفه شد؟ بیا کاملش کنیم'}</Typography>
                    <Typography sx={{ fontSize: 12, color: tokens.warningText }}>پاندا همین سؤال و جواب رسمی رو می‌دونه.</Typography>
                  </Box>
                </Box>
                <SolidButton onClick={() => chat(q.id)} sx={{ minHeight: 50, borderRadius: '14px', fontWeight: 800, gap: '8px' }}>
                  یادم بده
                  {msgPrice !== null && <Box component="span" sx={{ fontSize: 11, fontWeight: 500, opacity: 0.8 }}>· هر پیام {toFa(msgPrice)} بامبو</Box>}
                </SolidButton>
              </Box>
            ) : (
              <Box component="button" type="button" onClick={() => chat(q.id)}
                sx={{ minHeight: 44, border: 'none', bgcolor: 'transparent', color: tokens.accent, fontFamily: 'inherit', fontSize: 13, fontWeight: 700, cursor: 'pointer', display: 'flex', alignItems: 'center', justifyContent: 'center', gap: '6px' }}>
                <Icon name="chat" size={16} />سؤالی داری؟ از پاندا بپرس
              </Box>
            )}
            <ReportButton attemptId={attempt.id} questionId={q.id} key={q.id} />
          </>
        )}
      </Box>

      <FootBar>
        <Box sx={{ display: 'grid', gridTemplateColumns: 'repeat(2, minmax(0, 1fr))', gap: '10px' }}>
          <OutlineButton disabled={index === 0} onClick={() => show(index - 1)}>قبلی</OutlineButton>
          <SolidButton disabled={busy && last} onClick={() => show(last ? null : index + 1)}>{last ? 'دیدن نتیجه' : 'بعدی'}</SolidButton>
        </Box>
      </FootBar>
      {exitSheet}
    </>
  )
}

function Step({ n, line, strong, accent, children }: { n: string; line?: boolean; strong?: boolean; accent?: boolean; children: React.ReactNode }) {
  const done = n === 'done'
  return (
    <Box component="li" sx={{ display: 'flex', gap: '14px' }}>
      <Box sx={{ display: 'flex', flexDirection: 'column', alignItems: 'center', width: 32, flexShrink: 0 }}>
        <Box component="span" sx={{
          width: 32, height: 32, borderRadius: '16px', fontSize: 14, fontWeight: 900, display: 'flex', alignItems: 'center', justifyContent: 'center',
          ...(done ? { bgcolor: tokens.accent, color: tokens.accentOn }
            : strong ? { bgcolor: tokens.accentStrong, color: tokens.accentOn }
              : accent ? { bgcolor: tokens.warningSoft, color: tokens.warningText }
                : { bgcolor: tokens.accent, color: tokens.accentOn }),
        }}>
          {done ? <Icon name="check" size={16} /> : accent ? <Icon name="target" size={17} /> : n}
        </Box>
        {line && <Box component="span" sx={{ width: 2, flex: 1, minHeight: 20, bgcolor: done ? tokens.accent : tokens.borderStrong }} />}
      </Box>
      <Box sx={{ flex: 1, minWidth: 0, p: line ? '4px 0 24px' : '4px 0 0', display: 'flex', flexDirection: 'column', gap: '2px' }}>{children}</Box>
    </Box>
  )
}

function StepLabel({ n, children }: { n: string; children: React.ReactNode }) {
  return (
    <Box sx={{ display: 'flex', alignItems: 'center', gap: '6px', fontSize: 12, fontWeight: 800, color: tokens.accentStrong }}>
      <Box component="span" sx={{ width: 22, height: 22, borderRadius: '11px', bgcolor: tokens.accentPale, display: 'flex', alignItems: 'center', justifyContent: 'center' }}>{n}</Box>
      {children}
    </Box>
  )
}

function GradeTag({ grade }: { grade: SelfGrade | null }) {
  const t = grade ? TONES[GRADE_TONE[grade]] : TONES.success
  return (
    <Box component="span" sx={{ fontSize: 11, fontWeight: 700, borderRadius: '8px', p: '2px 8px', bgcolor: t.bg, color: t.fg }}>
      {grade ? GRADE_LABELS[grade] : 'مرور شد'}
    </Box>
  )
}

function AnswerSection({ q }: { q: AttemptQuestion }) {
  const [open, setOpen] = useState(false)
  if (!q.answer) return null
  return (
    <Box component="section" aria-label="پاسخ رسمی" sx={{ bgcolor: tokens.surface, border: `1px solid ${tokens.border}`, borderRadius: '20px', p: '14px', display: 'flex', flexDirection: 'column', gap: '10px', minWidth: 0 }}>
      <StepLabel n="۱">جوابت رو با پاسخ رسمی مقایسه کن</StepLabel>
      <Box sx={{ bgcolor: tokens.accentPale, borderRadius: '14px', p: '12px', overflowX: 'auto', minWidth: 0 }}>
        <MarkdownText sx={{ fontSize: 15, lineHeight: 1.9 }}>{q.answer.officialAnswerMd}</MarkdownText>
      </Box>
      {q.answer.explanationMd && (
        <>
          <Box component="button" type="button" onClick={() => setOpen(!open)} aria-expanded={open}
            sx={{ minHeight: 40, border: 'none', bgcolor: 'transparent', p: 0, fontFamily: 'inherit', fontSize: 13, fontWeight: 700, color: tokens.accent, cursor: 'pointer', display: 'flex', alignItems: 'center', gap: '6px' }}>
            <Icon name="bulb" size={16} />{open ? 'بستن توضیح' : 'توضیح قدم‌به‌قدم'}
            <Box sx={{ display: 'flex', transform: open ? 'rotate(180deg)' : 'none' }}><Icon name="chevron" size={14} /></Box>
          </Box>
          {open && (
            <Box sx={{ overflowX: 'auto', minWidth: 0 }}>
              <MarkdownText color={tokens.muted} sx={{ fontSize: 13, lineHeight: 1.9 }}>{q.answer.explanationMd}</MarkdownText>
              {q.answer.textbookRefs.length > 0 && (
                <Typography sx={{ fontSize: 12, color: tokens.muted, mt: '6px', display: 'flex', alignItems: 'center', gap: '6px' }}><Icon name="book" size={16} />کتاب درسی: {q.answer.textbookRefs.map(refLabel).join(' · ')}</Typography>
              )}
            </Box>
          )}
        </>
      )}
    </Box>
  )
}

function ReportButton({ attemptId, questionId }: { attemptId: string; questionId: string }) {
  const [open, setOpen] = useState(false)
  const [sent, setSent] = useState(false)
  const [sending, setSending] = useState(false)
  const [error, setError] = useState<string | null>(null)
  return (
    <>
      <Box component="button" type="button" disabled={sent} onClick={() => { setError(null); setOpen(true) }}
        sx={{ alignSelf: 'center', minHeight: 44, px: '6px', border: 'none', bgcolor: 'transparent', color: tokens.muted, fontFamily: 'inherit', fontSize: 12, cursor: 'pointer' }}>
        <Box component="span" sx={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
          <Icon name={sent ? 'check' : 'report'} size={16} />{sent ? 'گزارش ثبت شد؛ ممنون' : 'گزارش اشتباه در سؤال یا پاسخ'}
        </Box>
      </Box>
      <ReportSheet open={open} busy={sending} error={error} onClose={() => setOpen(false)}
        onSubmit={async (reason: ReportReason, note: string) => {
          setSending(true); setError(null)
          try { await reportQuestion(attemptId, questionId, reason, note); setSent(true); setOpen(false) }
          catch (e) {
            if (!(e instanceof ApiError && (e.status === 401 || e.status === 402))) setError(message(e))
          } finally { setSending(false) }
        }} />
    </>
  )
}
