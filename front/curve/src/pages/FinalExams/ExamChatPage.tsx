import { useCallback, useEffect, useRef, useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { Box, CircularProgress, Typography } from '@mui/material'
import { ApiError, errorMessage } from '../../shared/api/client'
import { billingApi } from '../../shared/api/billingApi'
import {
  getAttempt, markReviewed, openQuestionChat, type AttemptQuestion, type FinalExamAttempt,
} from '../../shared/api/finalExamApi'
import { GRADE_LABELS, mistakesOf, questionPreview } from '../../shared/api/finalExamMappers'
import {
  confirmReading, fetchSessionMessages, sendMessage, skipReading, streamSessionMessage, uploadTutorImage,
  type ChatMessage,
} from '../../shared/api/tutorApi'
import { MarkdownText } from '../../shared/components/MarkdownText'
import { useToast } from '../../shared/components/Toast'
import { useDocumentTitle } from '../../shared/hooks/useDocumentTitle'
import { invalidateBambooBalance } from '../../shared/hooks/useBambooBalance'
import { tokens } from '../../theme/tokens'
import { toFa } from '../../utils/faDigits'
import { ImageReadingCard } from '../Tutor/ImageReadingCard'
import { FullScreen } from './FinalExamAttemptPage'
import { TONES, iconBtnSx } from './components/tones'
import { Icon, Panda, ScreenBar, type IconName } from './components/ui'

interface Prices { message: number | null; image: number | null; balance: number | null }

const STILL_LOST = 'هنوز کامل نفهمیدم؛ ساده‌تر و با یه مثال دیگه توضیح بده'

/** Going over the exam's mistakes one by one with the tutor. Each question has
 * its own chat (opened by the final-exam API, so the tutor knows the question,
 * the official answer and the learner's self-grade); messages are ordinary
 * tutor messages, charged like any other. */
export function ExamChatPage() {
  const { id = '', questionId } = useParams()
  const nav = useNavigate()
  const toast = useToast()
  useDocumentTitle('مرور اشتباه‌ها با پاندا')

  const [attempt, setAttempt] = useState<FinalExamAttempt | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [current, setCurrent] = useState<string | null>(questionId ?? null)
  const [sessionId, setSessionId] = useState<string | null>(null)
  const [messages, setMessages] = useState<ChatMessage[]>([])
  const [streaming, setStreaming] = useState<string | null>(null)
  const [sending, setSending] = useState(false)
  const [askCheck, setAskCheck] = useState(false)
  const [ctxOpen, setCtxOpen] = useState(false)
  const [draft, setDraft] = useState('')
  const [confirming, setConfirming] = useState<string | null>(null)
  const [prices, setPrices] = useState<Prices>({ message: null, image: null, balance: null })
  const fileRef = useRef<HTMLInputElement>(null)
  const endRef = useRef<HTMLDivElement>(null)

  const refreshPrices = useCallback(() => {
    invalidateBambooBalance()
    billingApi.getMe().then((me) => setPrices({
      message: me.features['tutor.message']?.credit_price ?? null,
      image: me.features['tutor.image_read']?.credit_price ?? null,
      balance: me.credits?.balance ?? null,
    })).catch(() => { /* the footer just shows less */ })
  }, [])

  useEffect(() => {
    let alive = true
    getAttempt(id).then((a) => {
      if (!alive) return
      setAttempt(a)
      // no question in the link → the first mistake not gone over yet
      setCurrent((cur) => cur ?? (mistakesOf(a).find((m) => !a.reviewed.includes(m.id)) ?? mistakesOf(a)[0])?.id ?? null)
    }).catch((e) => alive && setError(errorMessage(e, 'بارگذاری امتحان ناموفق بود.')))
    refreshPrices()
    return () => { alive = false }
  }, [id, refreshPrices])

  // open (or reuse) the chat of the current question
  useEffect(() => {
    if (!current) return
    let alive = true
    setSessionId(null); setMessages([]); setAskCheck(false); setCtxOpen(false)
    openQuestionChat(id, current)
      .then(async ({ sessionId: sid }) => {
        const { messages: rows } = await fetchSessionMessages(sid)
        if (alive) { setSessionId(sid); setMessages(rows) }
      })
      .catch((e) => alive && setError(errorMessage(e, 'باز کردن گفتگو ناموفق بود.')))
    return () => { alive = false }
  }, [id, current])

  useEffect(() => { endRef.current?.scrollIntoView({ block: 'end' }) }, [messages, streaming, askCheck])

  if (error && !attempt) return <Typography role="alert" sx={{ p: '16px', color: tokens.error }}>{error}</Typography>
  if (!attempt) return <Box sx={{ display: 'grid', placeItems: 'center', minHeight: 240 }}><CircularProgress /></Box>

  const mistakes = mistakesOf(attempt)
  const q: AttemptQuestion | undefined = attempt.questions.find((x) => x.id === current)
  // a question reached from «سؤالی داری؟» (graded درست) is gone over on its own
  const list = q && !mistakes.includes(q) ? [q] : mistakes
  const idx = q ? list.indexOf(q) : -1
  const learned = q ? attempt.reviewed.includes(q.id) : false
  const nextQ = list.slice(idx + 1).find((m) => !attempt.reviewed.includes(m.id)) ?? list[idx + 1]
  const back = () => nav(`/app/final-exams/attempts/${attempt.id}`)

  if (!q) {
    return (
      <FullScreen>
        <Box sx={{ p: '24px 16px', display: 'flex', flexDirection: 'column', gap: '12px', alignItems: 'center', textAlign: 'center' }}>
          <Typography sx={{ fontSize: 15, fontWeight: 800 }}>اشتباهی برای مرور نیست</Typography>
          <Typography sx={{ fontSize: 13, color: tokens.muted }}>اول جواب‌هات رو تصحیح کن؛ سؤال‌هایی که نصفه یا غلط شدن اینجا میان.</Typography>
          <Box component="button" type="button" onClick={back} sx={{ minHeight: 48, px: '20px', border: 'none', borderRadius: '14px', bgcolor: tokens.accentStrong, color: tokens.accentOn, fontFamily: 'inherit', fontWeight: 800, cursor: 'pointer' }}>برگشت به نتیجه</Box>
        </Box>
      </FullScreen>
    )
  }

  const reload = async () => {
    if (!sessionId) return
    const { messages: rows } = await fetchSessionMessages(sessionId)
    setMessages(rows)
  }

  const send = async (text: string) => {
    const clean = text.trim()
    if (!sessionId || !clean || sending) return
    setSending(true); setAskCheck(false); setDraft('')
    const optimistic: ChatMessage = { author: 'user', text: clean }
    setMessages((m) => [...m, optimistic])
    setStreaming('')
    await streamSessionMessage(sessionId, clean, {
      onToken: (delta) => setStreaming((s) => (s ?? '') + delta),
      onDone: ({ user, ai }) => {
        setMessages((m) => [...m.filter((x) => x !== optimistic), user, ai])
        if (!learned) setAskCheck(true)
      },
      onError: (msg, code) => {
        setMessages((m) => m.filter((x) => x !== optimistic))
        setDraft(clean)
        // a spent balance already opened the upgrade sheet
        if (code !== 'PLAN_REQUIRED' && code !== 'QUOTA_EXCEEDED') toast.show(msg)
      },
    })
    setStreaming(null); setSending(false)
    refreshPrices()
  }

  const sendPhoto = async (file: File) => {
    if (!sessionId) return
    setSending(true); setAskCheck(false)
    try {
      const up = await uploadTutorImage(file)
      await sendMessage(sessionId, 'این عکس جواب منه؛ ببین کجاش اشتباهه', up.attachment_id)
      await reload()
    } catch (e) {
      if (!(e instanceof ApiError && e.status === 402)) toast.show(errorMessage(e, 'ارسال عکس ناموفق بود.'))
    } finally { setSending(false); refreshPrices() }
  }

  const gotIt = async () => {
    try {
      setAttempt(await markReviewed(attempt.id, q.id))
      setAskCheck(false)
    } catch (e) { toast.show(errorMessage(e, 'ثبت نشد. دوباره تلاش کن.')) }
  }

  const gradeTone = q.selfGrade ? TONES[q.selfGrade === 'zero' ? 'error' : q.selfGrade === 'half' ? 'warning' : 'success'] : TONES.neutral
  const chips: { label: string; icon: IconName; cost?: number | null; run: () => void }[] = [
    { label: 'قدم‌به‌قدم توضیح بده', icon: 'bulb', run: () => send('قدم‌به‌قدم توضیح بده') },
    q.selfGrade === 'zero' ? { label: 'چرا جوابم غلط بود؟', icon: 'target', run: () => send('چرا جوابم غلط بود؟') }
      : q.selfGrade === 'half' ? { label: 'کجاش رو جا انداختم؟', icon: 'target', run: () => send('کجاش رو جا انداختم؟') }
        : { label: 'یه سؤال مشابه ازم بپرس', icon: 'exam', run: () => send('یه سؤال مشابه همین ازم بپرس') },
    { label: 'عکس جوابم رو بفرستم', icon: 'camera', cost: prices.image, run: () => fileRef.current?.click() },
  ]
  const userBubble = { alignSelf: 'flex-end', maxWidth: '85%', bgcolor: tokens.accentStrong, color: tokens.accentOn, borderRadius: '18px 18px 6px 18px', p: '10px 12px', fontSize: 14, lineHeight: 1.9, whiteSpace: 'pre-wrap' } as const
  const aiBubble = { alignSelf: 'flex-start', maxWidth: '85%', minWidth: 0, bgcolor: tokens.surface, border: `1px solid ${tokens.border}`, borderRadius: '18px 18px 18px 6px', p: '10px 12px', color: tokens.fg, overflowX: 'auto' } as const

  return (
    <FullScreen>
      <ScreenBar>
        <Box sx={{ display: 'flex', alignItems: 'center', gap: '8px', p: '6px 8px' }}>
          <Box component="button" type="button" aria-label="برگشت به نتیجه" onClick={back} sx={iconBtnSx}><Icon name="back" size={22} /></Box>
          <Panda size={40} />
          <Box sx={{ flex: 1, minWidth: 0 }}>
            <Typography component="h1" sx={{ m: 0, fontSize: 15, fontWeight: 800 }}>مرور اشتباه‌ها با پاندا</Typography>
            <Typography sx={{ fontSize: 12, color: tokens.muted }}>{attempt.titleFa} · {attempt.sessionLabel}</Typography>
          </Box>
          {list.length > 1 && (
            <Box aria-label={`اشتباه ${toFa(idx + 1)} از ${toFa(list.length)}`} role="img" sx={{ display: 'flex', gap: '4px', alignItems: 'center', pl: '8px' }}>
              {list.map((m, n) => (
                <Box key={m.id} component="span" sx={{
                  width: n === idx ? 18 : 8, height: 8, borderRadius: '4px',
                  bgcolor: attempt.reviewed.includes(m.id) ? tokens.accent : n === idx ? tokens.accentStrong : tokens.borderStrong,
                }} />
              ))}
            </Box>
          )}
        </Box>
        <Box sx={{ p: '0 16px 10px', display: 'flex', flexDirection: 'column', gap: '8px' }}>
          <Box component="button" type="button" onClick={() => setCtxOpen(!ctxOpen)} aria-expanded={ctxOpen}
            sx={{ display: 'flex', alignItems: 'center', gap: '8px', minHeight: 48, px: '12px', border: `1px solid ${tokens.border}`, borderRadius: '14px', bgcolor: tokens.bg, fontFamily: 'inherit', cursor: 'pointer', textAlign: 'start' }}>
            <Typography component="span" sx={{ fontSize: 12, fontWeight: 800, color: tokens.fg, flexShrink: 0 }}>سؤال {toFa(q.label)}</Typography>
            <Typography component="span" sx={{ flex: 1, minWidth: 0, fontSize: 13, color: tokens.muted, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>{questionPreview(q.bodyMd)}</Typography>
            <Box component="span" sx={{ fontSize: 11, fontWeight: 700, borderRadius: '8px', p: '2px 8px', flexShrink: 0, ...(learned ? { bgcolor: TONES.success.bg, color: TONES.success.fg } : { bgcolor: gradeTone.bg, color: gradeTone.fg }) }}>
              {learned ? 'یاد گرفتی' : q.selfGrade ? GRADE_LABELS[q.selfGrade] : 'سؤال'}
            </Box>
            <Box component="span" sx={{ display: 'flex', flexShrink: 0, color: tokens.muted, transform: ctxOpen ? 'rotate(180deg)' : 'none' }}><Icon name="chevron" size={16} /></Box>
          </Box>
          {ctxOpen && (
            <Box sx={{ display: 'flex', flexDirection: 'column', gap: '8px', maxHeight: '40dvh', overflowY: 'auto' }}>
              <Box sx={{ overflowX: 'auto' }}><MarkdownText sx={{ fontSize: 16, lineHeight: 2 }}>{q.bodyMd}</MarkdownText></Box>
              {q.answer && (
                <Box sx={{ bgcolor: tokens.accentPale, borderRadius: '12px', p: '8px 10px', overflowX: 'auto', fontSize: 13 }}>
                  <Box component="b" sx={{ color: tokens.accentStrong }}>پاسخ رسمی:</Box>
                  <MarkdownText sx={{ fontSize: 13, lineHeight: 1.9 }}>{q.answer.officialAnswerMd}</MarkdownText>
                </Box>
              )}
            </Box>
          )}
        </Box>
      </ScreenBar>

      <Box component="main" aria-live="polite" sx={{ flex: 1, p: '14px 16px', display: 'flex', flexDirection: 'column', gap: '10px' }}>
        <Typography sx={{ fontSize: 11, color: tokens.muted, textAlign: 'center' }}>پاندا سؤال، پاسخ رسمی و نمره‌ای که به خودت دادی رو می‌دونه</Typography>
        {!sessionId && <Box sx={{ display: 'grid', placeItems: 'center', p: '24px' }}><CircularProgress size={22} /></Box>}
        {messages.map((m, i) => (
          m.author === 'user'
            ? <Box key={m.id ?? `u${i}`} sx={userBubble}>{m.text}</Box>
            : m.image_reading
              ? (
                <Box key={m.id ?? `a${i}`} sx={{ alignSelf: 'stretch' }}>
                  <ImageReadingCard reading={m.image_reading} sessionSubject="" busy={confirming === m.id}
                    onSkip={async () => {
                      if (!sessionId || !m.id) return
                      try { await skipReading(sessionId, m.id); await reload() } catch (e) { toast.show(errorMessage(e, 'رد کردن خوانش ناموفق بود.')) }
                    }}
                    onConfirm={async () => {
                      if (!sessionId || !m.id) return
                      setConfirming(m.id)
                      try {
                        await confirmReading(sessionId, m.id); await reload()
                        if (!learned) setAskCheck(true)
                      } catch (e) { toast.show(errorMessage(e, 'تأیید خوانش ناموفق بود.')) } finally { setConfirming(null) }
                    }} />
                </Box>
              )
              : <Box key={m.id ?? `a${i}`} sx={aiBubble}><MarkdownText sx={{ fontSize: 14, lineHeight: 1.9 }}>{m.text}</MarkdownText></Box>
        ))}
        {streaming !== null && (
          <Box sx={aiBubble}>{streaming ? <MarkdownText sx={{ fontSize: 14, lineHeight: 1.9 }}>{streaming}</MarkdownText> : <Typography sx={{ fontSize: 13, color: tokens.muted }}>پاندا داره فکر می‌کنه…</Typography>}</Box>
        )}

        {askCheck && !learned && !sending && (
          <Box sx={{ display: 'flex', flexDirection: 'column', gap: '8px', bgcolor: tokens.surface, border: `1px solid ${tokens.border}`, borderRadius: '16px', p: '12px' }}>
            <Typography sx={{ fontSize: 13, fontWeight: 800 }}>فهمیدی؟</Typography>
            <Box sx={{ display: 'grid', gridTemplateColumns: 'repeat(2, minmax(0, 1fr))', gap: '8px' }}>
              <Box component="button" type="button" onClick={() => send(STILL_LOST)} sx={{ minHeight: 46, border: `1px solid ${tokens.borderStrong}`, borderRadius: '12px', bgcolor: tokens.surface, color: tokens.fg, fontFamily: 'inherit', fontSize: 14, fontWeight: 700, cursor: 'pointer' }}>هنوز نه</Box>
              <Box component="button" type="button" onClick={gotIt} sx={{ minHeight: 46, border: 'none', borderRadius: '12px', bgcolor: tokens.accent, color: tokens.accentOn, fontFamily: 'inherit', fontSize: 14, fontWeight: 700, cursor: 'pointer' }}>آره، فهمیدم</Box>
            </Box>
          </Box>
        )}

        {learned && (
          <Box sx={{ display: 'flex', flexDirection: 'column', gap: '8px', bgcolor: tokens.accentPale, border: `1.5px solid ${tokens.accent}`, borderRadius: '16px', p: '12px' }}>
            <Box sx={{ display: 'flex', alignItems: 'center', gap: '8px', fontSize: 14, fontWeight: 800, color: tokens.accentStrong }}>
              <Icon name="check" size={18} />سؤال {toFa(q.label)} رو یاد گرفتی
            </Box>
            {nextQ && nextQ !== q
              ? <Box component="button" type="button" onClick={() => setCurrent(nextQ.id)} sx={{ minHeight: 48, border: 'none', borderRadius: '12px', bgcolor: tokens.accentStrong, color: tokens.accentOn, fontFamily: 'inherit', fontSize: 14, fontWeight: 800, cursor: 'pointer' }}>اشتباه بعدی: سؤال {toFa(nextQ.label)}</Box>
              : <Box component="button" type="button" onClick={back} sx={{ minHeight: 48, border: 'none', borderRadius: '12px', bgcolor: tokens.accentStrong, color: tokens.accentOn, fontFamily: 'inherit', fontSize: 14, fontWeight: 800, cursor: 'pointer' }}>برگشت به نتیجه‌ی امتحان</Box>}
          </Box>
        )}
        <div ref={endRef} />
      </Box>

      <Box sx={{ position: 'sticky', bottom: 0, zIndex: 10, bgcolor: tokens.bg }}>
        {!learned && !sending && sessionId && (
          <Box sx={{ display: 'flex', flexDirection: 'column', gap: '6px', p: '8px 16px' }}>
            {chips.map((c) => (
              <Box key={c.label} component="button" type="button" onClick={c.run}
                sx={{ width: '100%', minHeight: 44, px: '14px', borderRadius: '14px', border: `1px solid ${tokens.accentSoft}`, bgcolor: tokens.surface, color: tokens.accentStrong, fontFamily: 'inherit', fontSize: 14, fontWeight: 700, cursor: 'pointer', display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: '6px', textAlign: 'start' }}>
                <Box component="span" sx={{ display: 'flex', alignItems: 'center', gap: '8px' }}><Icon name={c.icon} size={18} />{c.label}</Box>
                {c.cost ? <Box component="span" sx={{ fontSize: 11, fontWeight: 500, color: tokens.muted }}>{toFa(c.cost)} بامبو</Box> : null}
              </Box>
            ))}
          </Box>
        )}
        <Box component="footer" sx={{ bgcolor: tokens.surface, borderTop: `1px solid ${tokens.border}`, p: '8px 12px calc(12px + env(safe-area-inset-bottom))', display: 'flex', flexDirection: 'column', gap: '6px' }}>
          <Box component="form" onSubmit={(e: React.FormEvent) => { e.preventDefault(); void send(draft) }} sx={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
            <Box component="button" type="button" disabled={sending || !sessionId} onClick={() => fileRef.current?.click()}
              aria-label={`فرستادن عکس جواب${prices.image ? ` (${toFa(prices.image)} بامبو)` : ''}`}
              sx={{ width: 44, height: 44, flexShrink: 0, borderRadius: '14px', border: `1px solid ${tokens.borderStrong}`, bgcolor: tokens.surface, color: tokens.muted, display: 'flex', alignItems: 'center', justifyContent: 'center', cursor: 'pointer' }}>
              <Icon name="camera" />
            </Box>
            <Box component="label" htmlFor="exam-chat-input" sx={{ position: 'absolute', width: 1, height: 1, overflow: 'hidden', clip: 'rect(0 0 0 0)' }}>پیام</Box>
            <Box component="input" id="exam-chat-input" value={draft} onChange={(e: React.ChangeEvent<HTMLInputElement>) => setDraft(e.target.value)}
              placeholder="یا سؤال خودت رو بپرس…" disabled={!sessionId}
              sx={{ flex: 1, minWidth: 0, height: 44, boxSizing: 'border-box', border: `1px solid ${tokens.borderStrong}`, borderRadius: '14px', px: '12px', fontFamily: 'inherit', fontSize: 14, bgcolor: tokens.bg, color: tokens.fg }} />
            <Box component="button" type="submit" aria-label="ارسال" disabled={sending || !draft.trim() || !sessionId}
              sx={{ width: 44, height: 44, flexShrink: 0, borderRadius: '14px', border: 'none', bgcolor: tokens.accentStrong, color: tokens.accentOn, display: 'flex', alignItems: 'center', justifyContent: 'center', cursor: 'pointer', '&:disabled': { opacity: 0.5 } }}>
              {sending ? <CircularProgress size={18} sx={{ color: 'inherit' }} /> : <Icon name="send" />}
            </Box>
            <input ref={fileRef} type="file" accept="image/*" hidden
              onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ''; if (f) void sendPhoto(f) }} />
          </Box>
          {(prices.message !== null || prices.balance !== null) && (
            <Typography sx={{ fontSize: 11, color: tokens.muted, textAlign: 'center' }}>
              {prices.message !== null ? `هر پیام ${toFa(prices.message)} بامبو` : ''}
              {prices.message !== null && prices.balance !== null ? ' · ' : ''}
              {prices.balance !== null ? `${toFa(prices.balance)} بامبو داری` : ''}
            </Typography>
          )}
        </Box>
      </Box>
    </FullScreen>
  )
}
