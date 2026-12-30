import { useCallback, useEffect, useRef, useState } from 'react'
import { Alert, Box, Typography } from '@mui/material'
import { Navigate, useNavigate, useSearchParams } from 'react-router-dom'
import { tokens } from '../../theme/tokens'
import { APP_INLINE_GUTTER } from '../../theme/layout'
import {
  ArrowDown, BookOpen, ChevronDown, ChevronLeft, ChevronRight, ChevronUp,
  CircleCheck, CornerDownLeft, Lightbulb, Menu, SquarePen,
} from 'lucide-react'
import { useTutorViewport } from './useTutorViewport'
import { useTutorImage } from './useTutorImage'
import { TutorComposer } from './components/TutorComposer'
import styles from './TutorPage.module.css'
import { GeneratingLoader } from '../../shared/components/GeneratingLoader'
import { MarkdownText } from '../../shared/components/MarkdownText'
import { useToast } from '../../shared/components/Toast'
import { TutorHistorySheet } from './components/TutorHistorySheet'
import { StreamStatus } from './components/StreamStatus'
import { usePreview } from './usePreview'
import { useTurn } from './turnController'
import { useTurnVoice } from './useTurnVoice'
import { TeachingCards } from './components/TeachingCards'
import { TurnPrompt } from './components/TurnPrompt'
import { useEntry } from '../../shared/entry/entryContext'
import { prepareTutorAnswer } from '../../shared/markdown/tutorReadability'
import { RoadmapSuggestionCard } from './components/RoadmapSuggestionCard'
import { BambooChip } from '../../shared/components/BambooChip'
import { submitAnswerFeedback, trackEvent } from '../../shared/api/analyticsApi'
import { QuizCard } from './components/QuizCard'
import { TutorSourcesSheet } from './components/TutorSourcesSheet'
import { ImageReadingCard } from './ImageReadingCard'
import { VoiceMessageBubble } from './components/VoiceMessageBubble'
import {
  fetchSubjects,
  listSessions,
  fetchSessionMessages,
  tutorMediaUrl,
  confirmReading,
  skipReading,
} from '../../shared/api/tutorApi'
import { errorMessage } from '../../shared/api/client'
import type { SubjectInfo, ChatMessage, EvidenceSource, ChatSession } from '../../shared/api/tutorApi'
import { useOnlineStatus } from '../../shared/hooks/useOnlineStatus'
import { useAuth } from '../../shared/hooks/useAuth'
import { fetchCapabilities } from '../../shared/api/authApi'
import {
  EMPTY_CAPABILITIES, isPrimaryUser, visibleSubjects,
  type PrimaryCapabilities,
} from '../../shared/primary'
import { PrimaryButton } from '../../shared/components/Buttons'
import { useDocumentTitle } from '../../shared/hooks/useDocumentTitle'
import { saveLastTutorSession, clearLastTutorSession } from '../../utils/storage'
import { toFa } from '../../utils/faDigits'
import { todayFa, timeFa } from '../../utils/faDate'
import pandaChatHeader from '../../assets/mascot/panda-chat-header.webp'
import pandaAvatar from '../../assets/mascot/panda-avatar.webp'
import chatEmptyIcon from '../../assets/img/Timer/chat.webp'

type UiMsg = ChatMessage & { sentAt?: string }

/** How the connection badge reads for each real connection state. */
const STATUS_META = {
  online: { label: 'آنلاین', color: '#28b765' },
  offline: { label: 'آفلاین', color: tokens.error1 },
  unreachable: { label: 'در دسترس نیست', color: tokens.amberText },
} as const

/** A subject-matched editable starter for an empty chat (M1/B2). */
function sampleQuestionFor(subject: string | null): string {
  const s = subject ?? ''
  const samples: Array<[RegExp, string]> = [
    [/ادبیات|فارسی/, 'قرابت معنایی رو با یک مثال برام توضیح بده'],
    [/ریاضی|حساب/, 'مشتق رو با یک مثال ساده برام توضیح بده'],
    [/شیمی/, 'پیوند کووالانسی رو با یک مثال برام توضیح بده'],
    [/فیزیک/, 'قانون دوم نیوتن رو با یک مثال برام توضیح بده'],
    [/عربی/, 'قواعد این درس رو با یک مثال ساده توضیح بده'],
    [/دینی|دین و زندگی|قرآن/, 'یک مفهوم کلیدی این درس رو ساده توضیح بده'],
    [/زبان/, 'یک قاعدهٔ گرامری مهم این درس رو با مثال توضیح بده'],
    [/زیست/, 'ساختار سلول رو ساده توضیح بده'],
    [/زمین/, 'چرخهٔ سنگ‌ها رو ساده توضیح بده'],
  ]
  for (const [pattern, sample] of samples) {
    if (pattern.test(s)) return sample
  }
  return 'یک سؤال از درس امروزت رو اینجا بنویس'
}

export function TutorPage() {
  const [params] = useSearchParams()
  const nav = useNavigate()
  const sessionParam = params.get('session')
  const {user} = useAuth()
  const { firstTurn, handoff, setHandoff } = useEntry()
  // A fast reply can arrive before the first chat frame. Keep the composer
  // mounted while the URL catches up so it remains the same transition target.
  const id = sessionParam || (handoff?.owner === user?.id && handoff?.result.session.id) || ''
  useEffect(() => {
    if (sessionParam) setHandoff(undefined)
    else if (id) void nav('/app/tutor?session=' + encodeURIComponent(id), { replace: true })
  }, [sessionParam, id, nav, setHandoff])
  if (!id && !firstTurn.busy && !firstTurn.waiting && !firstTurn.unresolved)
    return <Navigate to="/app/home" replace />
  return <Conversation key={JSON.stringify([id,user?.id,user?.grade])} id={id} />
}

function Conversation({id}:{id:string}) {
  const nav = useNavigate()
  const toast = useToast()
  const { user } = useAuth()
  const primaryUser = isPrimaryUser(user)
  const [caps, setCaps] = useState<PrimaryCapabilities>(EMPTY_CAPABILITIES)
  const [capsStatus, setCapsStatus] = useState<'loading' | 'ok' | 'error'>('loading')
  const [subjects, setSubjects] = useState<SubjectInfo[]>([])
  const { handoff, conversations, firstTurn } = useEntry()
  const [initial] = useState(() => handoff?.owner === user?.id && handoff?.result.session.id === id ? handoff.result : null)
  const [session, setSession] = useState<ChatSession | null>(initial?.session ?? null)
  const selectedSubject = session?.subject ?? null
  const sessionId = session?.id ?? null
  const revision = session?.subject_revision ?? 0
  const [fresh, setFresh] = useState(initial?.ai.id)
  const seen = useRef<string | null>(null)
  const [messages, setMessages] = useState<UiMsg[]>(initial ? [initial.user, initial.ai] : [])
  // Only the newest question is answerable: the backend grades the last quiz in
  // the session and nothing else (TutorService._pending_quiz), so an older card
  // must render read-only rather than posting an answer nobody will grade.
  const liveQuizIndex = messages.reduce(
    (found, m, i) => (m.quiz ? i : found), -1)
  const scope = JSON.stringify([user?.id,user?.grade,id])
  const [draft, setDraft] = useState(()=>conversations.current.get(scope)?.text ?? '')
  const [loadingSession, setLoadingSession] = useState(!!id && !initial)
  const attachment = useTutorImage(sessionId,conversations.current.get(scope)?.image)
  const { pendingImage, setPendingImage } = attachment
  const [confirming, setConfirming] = useState<string | null>(null)
  const [hintsOpen, setHintsOpen] = useState(false)
  const [activeSources, setActiveSources] = useState<EvidenceSource[]>([])
  // The AI message whose roadmap the learner asked for just now: its card
  // opens the price sheet by itself (they already said «make one»).
  const [costSheetFor, setCostSheetFor] = useState<string | null>(null)
  const [sourcesOpen, setSourcesOpen] = useState(false)
  const [historyOpen, setHistoryOpen] = useState(false)
  const [historyMode, setHistoryMode] = useState<'list' | 'new'>('list')
  // bumped after each sent message so the sheet refetches in the new order
  const [historyKey, setHistoryKey] = useState(0)
  const [gotAnswerFor, setGotAnswerFor] = useState<string | null>(null)
  const [feedbackFor, setFeedbackFor] = useState<string | null>(null)
  const [feedbackBusy, setFeedbackBusy] = useState(false)
  const draftRef = useRef<HTMLTextAreaElement>(null)
  const connection = useOnlineStatus()
  const offline = connection !== 'online'

  useDocumentTitle('چت')

  // capabilities + subject list reload on account/grade change
  const loadCapabilities = useCallback(async () => {
    setCapsStatus('loading')
    try {
      setCaps(await fetchCapabilities())
      setCapsStatus('ok')
    } catch {
      setCapsStatus('error')
    }
  }, [])
  const loadSubjects = useCallback(async () => {
    try {
      const r = await fetchSubjects()
      setSubjects(r.subjects)
    } catch (e: unknown) {
      toast.show(errorMessage(e, 'بارگذاری درس‌ها ناموفق بود.'))
    }
  }, [toast])
  useEffect(() => { if (id) void loadCapabilities() }, [id, loadCapabilities, user?.id, user?.grade])
  useEffect(() => { if (id) void loadSubjects() }, [id, loadSubjects, user?.id, user?.grade])
  // Entering the tutor page is a funnel step for activation analytics.
  const entered = useRef(false)
  useEffect(() => {
    if (!id) return
    if (!entered.current) trackEvent('tutor_entered')
    entered.current = true
  }, [id])
  // a primary learner with capabilities unavailable/off must not start a new
  // educational action; high-school V1 keeps working on a capabilities outage.
  const primaryBlocked = primaryUser && (
    capsStatus !== 'ok' || !caps.primary_active
  )
  const shownSubjects = primaryBlocked
    ? []
    : (primaryUser ? visibleSubjects(subjects, user) : subjects)

  const updateDraft = setDraft
  useEffect(() => {
    if (!sessionId) return
    if (draft || pendingImage) conversations.current.set(scope,{text:draft,image:pendingImage})
    else conversations.current.delete(scope)
  },[draft,pendingImage,conversations,scope,sessionId])
  const sessionTurn = useTurn({
    owner: sessionId ? user?.id : undefined,
    session: sessionId ? {id:sessionId,revision} : undefined,
    onSwitch: setSession,
    onDone(result) {
      if (result.session.id !== id) return
      const sentAt = new Date().toISOString()
      setSession(result.session)
      setMessages(prev => [...prev.filter(m => !m.id || (m.id !== result.user.id && m.id !== result.ai.id)),
        {...result.user,sentAt}, {...result.ai,sentAt}])
      setFresh(result.ai.id)
      setHistoryKey(k=>k+1)
      setPendingImage(null)
      setDraft('')
      if (messages.some(m=>m.image_reading?.status === 'pending')) void reloadMessages().catch(()=>{})
    },
  })
  const turn = id ? sessionTurn : firstTurn
  const outgoing = turn.outgoing
  const localPreview = usePreview(outgoing?.file)
  const outgoingImage = localPreview ?? (outgoing?.attachment_id ? pendingImage?.url : null)
  const { voice, converting } = useTurnVoice({
    scope: sessionId ?? undefined,
    enabled: !!sessionId && !turn.busy && !turn.unresolved && !attachment.preview && !primaryBlocked && !loadingSession,
    offline, hasImage:!!pendingImage, onDraft:updateDraft,
    onSend:(text,voice_id)=>void turn.send({text,voice_id,attachment_id:pendingImage?.attachment_id}),
  })
  const sending = turn.busy || converting || !!turn.unresolved || !!turn.waiting
  const { pageRef, areaRef, threadRef, onScroll, jumpToLatest, showLatest } =
    useTutorViewport(sessionId, loadingSession, sending, fresh)

  useEffect(()=>{
    const ai = messages.at(-1)
    if (!fresh || seen.current === fresh || ai?.id !== fresh) return
    const options = {session_id:id,message_id:fresh}
    const frame = requestAnimationFrame(()=>{
      seen.current = fresh
      trackEvent('answer_display_started',options)
      if (ai.suggested_roadmap?.reason_code === 'user_request' && (ai.suggested_roadmap.status ?? 'pending') === 'pending') {
        setCostSheetFor(fresh)
      }
      trackEvent('answer_display_completed',options)
    })
    return ()=>cancelAnimationFrame(frame)
  },[fresh,id,messages])

  const closeSources = useCallback(() => {
    setSourcesOpen(false)
    setActiveSources([])
  }, [])

  const hasDraft = !!draft.trim()
  useEffect(() => {
    setHintsOpen(false)
  }, [sessionId, messages.length, pendingImage, attachment.preview, hasDraft])

  // poll for accepted suggestions until they resolve to created/failed
  useEffect(() => {
    const hasAccepted = messages.some(
      (m) => m.author === 'ai' && m.suggested_roadmap?.status === 'accepted',
    )
    if (!hasAccepted || !sessionId) return
    let cancelled = false
    const t = window.setInterval(async () => {
      try {
        const { messages: fresh } = await fetchSessionMessages(sessionId)
        if (cancelled) return
        setMessages((prev) => {
          let anyCreated = false
          const next = prev.map((m) => {
            if (m.author !== 'ai' || !m.id || !m.suggested_roadmap) return m
            const f = fresh.find((x) => x.id === m.id)
            if (!f?.suggested_roadmap) return m
            const prevStatus = m.suggested_roadmap.status
            const newStatus = f.suggested_roadmap.status ?? prevStatus
            if (newStatus === 'created' && prevStatus === 'accepted') anyCreated = true
            return { ...m, suggested_roadmap: { ...m.suggested_roadmap, ...f.suggested_roadmap } }
          })
          if (anyCreated) toast.show(`درسنامه آماده شد`)
          return next
        })
      } catch {
        /* swallow — next tick retries */
      }
    }, 5000)
    return () => {
      cancelled = true
      window.clearInterval(t)
    }
  }, [messages, sessionId, toast])

  useEffect(() => {
    if (!id) return
    let ignore = false
    if (initial) { saveLastTutorSession(id); return }
    async function load() {
      try {
        const {sessions} = await listSessions()
        const current = sessions.find(chat=>chat.id === id)
        if (ignore) return
        if (!current) throw Error()
        const data = await fetchSessionMessages(id)
        if (ignore) return
        setSession(current)
        setMessages(data.messages)
        saveLastTutorSession(id)
      } catch (error) {
        if (!ignore) toast.show(errorMessage(error,'باز کردن گفتگو ناموفق بود.'))
      } finally {
        if (!ignore) setLoadingSession(false)
      }
    }
    void load()
    return () => { ignore = true }
  },[id,initial,toast])

  async function reloadMessages() {
    const {messages:items} = await fetchSessionMessages(id)
    setMessages(items)
  }

  function send(text:string) {
    if (sending || offline || primaryBlocked || !sessionId) return
    if (!text.trim() && !pendingImage) return
    return turn.send({text:text.trim(),attachment_id:pendingImage?.attachment_id})
  }

  // Follow-ups belong to the newest answer only: buttons under an old answer
  // read as acting on it, but they would act on the conversation's end.
  const latest = messages.at(-1)
  const samplePrompt = sampleQuestionFor(selectedSubject)
  const followUps = latest?.next_actions?.length
    ? latest.next_actions.slice(0, 2)
    : [
        { label: 'یه مثال دیگه بزن', prompt: 'یه مثال دیگه بزن' },
        { label: 'ساده‌تر بگو', prompt: 'این بخش رو ساده‌تر بگو' },
        ...(primaryUser ? [] : [{ label: 'نمونه سؤال بده', prompt: 'یک نمونه سؤال از این مبحث بده' }]),
      ]
  const actionsDisabled = sending || offline || primaryBlocked || !!pendingImage
    || !!attachment.preview || voice.phase !== 'idle' || hasDraft
  const newChat = () => nav('/app/home', { replace: true, viewTransition: true })
  const firstDate = messages[0]?.sentAt ? todayFa(new Date(messages[0].sentAt)) : null

  // A user message carries no `image_reading` of its own — only the AI card
  // that follows it does. Detect "this user message had an image" from that
  // neighbour so the 30-day-expired placeholder can render without a request.
  function wasImageMessage(index: number): boolean {
    return Boolean(messages[index + 1]?.image_reading || messages[index + 1]?.teaching?.reading)
  }

  return (
    <Box ref={pageRef} className={styles.page} sx={{ mt: '-20px', mx: `calc(-1 * ${APP_INLINE_GUTTER})` }}>
      <header className={styles.header}>
        <button type="button" className={styles.icon} aria-label="بازگشت" onClick={newChat}>
          <ChevronRight size={23} strokeWidth={2.25} />
        </button>
        <div className={styles.avatar}>
          <img src={pandaChatHeader} alt="" />
          <span className={styles.presence} role="status" aria-label={STATUS_META[connection].label}
            style={{ backgroundColor: STATUS_META[connection].color }} />
        </div>
        <div className={styles.identity}>
          <h1>پاندرابات</h1>
          {selectedSubject ? (
            <button type="button" className={styles.subject} disabled={sending || primaryBlocked}
              onClick={()=>{setHistoryMode('new');setHistoryOpen(true)}}
              aria-label={`تغییر درس (${selectedSubject})`}>
              <span>{selectedSubject}</span>
              <ChevronDown size={15} strokeWidth={2.15} />
            </button>
          ) : (
            <div className={styles.connection}>{STATUS_META[connection].label}</div>
          )}
        </div>
        <div className={styles.balance}><BambooChip tone="light" /></div>
        <button type="button" className={styles.icon} title="گفتگوی جدید" aria-label="گفتگوی جدید" onClick={newChat}>
          <SquarePen size={21} strokeWidth={1.85} />
        </button>
        <button type="button" className={styles.icon} title="گفتگوهای من" aria-label="گفتگوهای من"
          onClick={() => { setHistoryMode('list'); setHistoryOpen(true) }}>
          <Menu size={23} strokeWidth={1.9} />
        </button>
      </header>
      {primaryBlocked && capsStatus !== 'loading' && (
        <Alert
          severity="warning"
          sx={{ mb: '12px' }}
          action={
            <PrimaryButton
              onClick={() => { void loadCapabilities(); void loadSubjects() }}
              sx={{ minHeight: 34, px: '12px', fontSize: 12 }}
            >
              تلاش مجدد
            </PrimaryButton>
          }
        >
          {capsStatus === 'error'
            ? 'دریافت وضعیت درس‌های دبستان ناموفق بود. برای ادامه دوباره تلاش کن.'
            : 'امکانات پایه‌های دبستان برای این حساب در حال حاضر فعال نیست.'}
        </Alert>
      )}
      <div className={styles.conversation}>
        <div ref={areaRef} className={styles.area} role="log" aria-label="پیام‌های گفتگو" onScroll={onScroll}>
          <div className={styles.thread} ref={threadRef}>
            {!id ? null : loadingSession ? (
              <GeneratingLoader title="در حال باز کردن گفتگو" subtitle="گفتگوی این درس را آماده می‌کنم…" lines={2} />
            ) : !sessionId ? (
              <Box className="ta-chat-empty" sx={{ m: 'auto', textAlign: 'center', color: tokens.muted, fontSize: 13, maxWidth: 280, lineHeight: 1.8 }}>
                <Box sx={{ mb: '10px' }}>
                  <Box
                    component="img"
                    src={chatEmptyIcon}
                    alt=""
                    sx={{ width: '100%', maxWidth: 270, height: 'auto', objectFit: 'contain' }}
                  />
                </Box>
                <Box
                  component="button"
                  type="button"
                  onClick={newChat}
                  sx={{
                    display: 'block', mt: '14px', mx: 'auto', px: '18px', py: '10px',
                    border: 'none', borderRadius: '12px', bgcolor: tokens.tealDark,
                    color: tokens.accentOn, fontFamily: 'inherit', fontSize: 13,
                    fontWeight: 800, cursor: 'pointer',
                  }}
                >
                  برگشت به خانه
                </Box>
              </Box>
            ) : !messages.length ? (
              <Box sx={{ m: 'auto', textAlign: 'center', maxWidth: 310 }}>
                <Typography sx={{ mb: '14px', fontWeight: 700 }}>از {selectedSubject} چی می‌خوای بپرسی؟</Typography>
                {!draft && !pendingImage && !attachment.preview && (
                  <button type="button" className={styles.hint} onClick={() => {
                    updateDraft(samplePrompt)
                    draftRef.current?.focus()
                  }}>
                    <Lightbulb size={17} />{samplePrompt}
                  </button>
                )}
              </Box>
            ) : (
              <>
                {firstDate && <div className={styles.date}>{firstDate === todayFa() ? 'امروز' : firstDate}</div>}
                {messages.map((m, i) => (
                  <article
                    data-current-answer={fresh && fresh === m.id ? 'true' : undefined}
                    key={m.id ?? i}
                    className={m.author === 'ai' ? styles.answer : styles.question}
                    aria-label={m.author === 'ai' ? 'پاندرابات' : 'شما'}
                    title={m.sentAt ? timeFa(m.sentAt) : undefined}
                  >
                    {m.author === 'ai' && <img src={pandaAvatar} alt="" />}
                    <div className={m.author === 'ai' ? styles.answerBody : undefined}>
                      {m.author === 'user' && m.subject_at_send && i > 0 && messages[i-1]?.subject_at_send !== m.subject_at_send &&
                        <small className={styles.switchLabel}>ادامه با درس {m.subject_at_send}</small>}
                      {m.author === 'ai' && m.id && m.teaching?.version === 1 && m.teaching.cards.length ? (
                        <TeachingCards message={m} fresh={fresh === m.id}
                          disabled={actionsDisabled || (m.subject_revision != null && m.subject_revision !== revision)}
                          onAsk={(text,focus)=>void turn.send({text,focus})}
                          onCorrect={(text,correction_of)=>void turn.send({text,correction_of})}
                          onSources={()=>{setActiveSources(m.evidence?.sources ?? []);setSourcesOpen(true)}}/>
                      ) : m.author === 'ai' && m.image_reading ? (
                        // m.text is a plain-text fallback of this same card, kept
                        // for clients that don't render image_reading — shown here
                        // it would just repeat the reading, so skip it.
                        <ImageReadingCard
                          reading={m.image_reading}
                          sessionSubject={m.subject_at_send ?? selectedSubject ?? ''}
                          busy={confirming === m.id}
                          onSkip={async () => {
                            if (!sessionId || !m.id) return
                            try {
                              await skipReading(sessionId, m.id)
                              await reloadMessages()
                            } catch (e: unknown) {
                              toast.show(errorMessage(e, 'رد کردن خوانش ناموفق بود.'))
                            }
                          }}
                          onConfirm={async () => {
                            if (!sessionId || !m.id) return
                            setConfirming(m.id)
                            try {
                              await confirmReading(sessionId, m.id)
                              // Status changed server-side and a new answer
                              // message was appended — refetch rather than
                              // patching two messages by hand.
                              await reloadMessages()
                            } catch (e: unknown) {
                              toast.show(errorMessage(e, 'تأیید خوانش ناموفق بود.'))
                            } finally {
                              setConfirming(null)
                            }
                          }}
                        />
                      ) : m.author === 'ai' ? (
                        // A tap on a superscript source number opens this
                        // answer's sources, like the «مراجع» button below it.
                        <Box
                          onClick={(e) => {
                            if (!m.evidence?.sources?.length) return
                            if (!(e.target as HTMLElement).closest('.ta-cite')) return
                            setActiveSources(m.evidence.sources)
                            setSourcesOpen(true)
                          }}
                        >
                          <MarkdownText citations dir="rtl" color="inherit" sx={{
                            fontSize: 15, fontWeight: 450, lineHeight: '28px',
                            '& p': { mb: '5px', paddingInlineEnd: 'clamp(0px, 30vw - 100px, 24px)' },
                            '& > p:first-of-type': { fontSize: 15.5, fontWeight: m.evidence?.sources?.length ? 675 : 655 },
                            '& strong': { fontWeight: 675 },
                            '& sup.ta-cite': {
                              display: 'inline-block', minWidth: 22, verticalAlign: '2px', textAlign: 'center',
                              fontSize: 10.5, fontWeight: 680, lineHeight: '17px', borderRadius: '5px',
                              bgcolor: '#e7f2ef', color: 'var(--chat-teal)',
                            },
                          }}>
                            {[prepareTutorAnswer(m.text, m.evidence?.sources?.length ?? 0),
                              m.suggested_roadmap?.closing_line].filter(Boolean).join('\n\n')}
                          </MarkdownText>
                        </Box>
                      ) : (
                        <>
                          {m.attachment_url ? (
                            <Box
                              component="img"
                              src={tutorMediaUrl(m.attachment_url)}
                              alt="عکس ارسالی"
                              sx={{
                                // Tall enough that a photographed textbook page or
                                // chart is scannable against its own verbatim
                                // chips in the reading card below — the whole
                                // point of showing those chips is to check them
                                // against a picture the student can actually read.
                                display: 'block', maxWidth: '100%', maxHeight: 360,
                                borderRadius: '10px',
                                mb: m.text || m.voice_url ? '8px' : 0,
                              }}
                            />
                          ) : wasImageMessage(i) ? (
                            // Retention removed the file after 30 days; the
                            // reading and its answer stay.
                            <Typography
                              sx={{
                                m: 0, mb: m.text || m.voice_url ? '8px' : 0,
                                fontSize: 11.5, fontStyle: 'italic', opacity: 0.75,
                              }}
                            >
                              تصویر پس از ۳۰ روز حذف شده است.
                            </Typography>
                          ) : null}
                          {m.voice_url ? (
                            <VoiceMessageBubble
                              url={m.voice_url ? tutorMediaUrl(m.voice_url) : null}
                              durationMs={m.voice_duration_ms}
                              waveform={m.voice_waveform}
                              transcript={m.text}
                            />
                          ) : (
                            m.text && (
                              <p>{m.text}</p>
                            )
                          )}
                        </>
                      )}
                      {m.author === 'ai' && m.quiz?.options?.length ? (
                        <Box sx={{ mt: '10px' }}>
                          <QuizCard
                            quiz={m.quiz}
                            live={i === liveQuizIndex && (m.subject_revision == null || m.subject_revision === revision)}
                            disabled={actionsDisabled}
                            onAnswer={(option) => void send(option)}
                          />
                        </Box>
                      ) : null}
                      {m.author === 'ai'
                        && m.answer_meta?.grounding_status === 'unsupported' ? (
                        <Box
                          sx={{
                            mt: '10px',
                            px: '11px', py: '8px',
                            border: `1px solid ${tokens.warningBorder}`,
                            borderRadius: '10px',
                            bgcolor: tokens.warningPale,
                            color: tokens.warningText,
                            fontSize: 11.5, lineHeight: 1.8,
                          }}
                        >
                          این پاسخ در متن کتاب‌های درسی پیدا نشد، پس ممکن است دقیق نباشد.
                        </Box>
                      ) : null}
                      {m.author === 'ai' && m.evidence?.sources?.length
                        && m.answer_meta?.grounding_status !== 'unsupported' ? (
                        <button type="button" className={styles.sources}
                          aria-label={`نمایش ${toFa(m.evidence.sources.length)} مرجع این پاسخ`}
                          onClick={() => {
                            setActiveSources(m.evidence?.sources ?? [])
                            setSourcesOpen(true)
                          }}
                        >
                          <BookOpen size={16} />
                          {toFa(m.evidence.sources.length)} منبع
                          <ChevronLeft size={14} />
                        </button>
                      ) : null}
                      {m.author === 'ai' && i === messages.length - 1
                        && !outgoing && m.answer_meta?.question_type !== 'greeting'
                        && !m.image_reading && m.answer_meta?.grounding_status !== 'unsupported' && (
                        <>
                          <div className={styles.tools}>
                            {!m.teaching && <button type="button" className={styles.hintToggle}
                              aria-expanded={hintsOpen} aria-controls="tutor-hints"
                              onClick={() => setHintsOpen(!hintsOpen)}>
                              <Lightbulb size={17} strokeWidth={1.9} />
                              پیشنهادها
                              {hintsOpen ? <ChevronUp size={15} /> : <ChevronDown size={15} />}
                            </button>}
                            {m.id && (
                              <button type="button" className={styles.feedback}
                                disabled={gotAnswerFor === m.id}
                                onClick={() => {
                                  if (!m.id || gotAnswerFor === m.id) return
                                  setGotAnswerFor(m.id)
                                  setHintsOpen(false)
                                  trackEvent('got_answer', { session_id: sessionId ?? undefined, message_id: m.id })
                                  toast.show('خوشحالم که کمکت کرد!')
                                }}>
                                <CircleCheck size={17} strokeWidth={1.8} />
                                {gotAnswerFor === m.id ? 'ثبت شد' : 'جوابم رو گرفتم'}
                              </button>
                            )}
                          </div>
                          {!m.teaching && <div id="tutor-hints" hidden={!hintsOpen}>
                            <div className={styles.choices}>
                              {followUps.map((action) => (
                                <button key={action.prompt} type="button" className={styles.hint}
                                  disabled={actionsDisabled} onClick={() => void send(action.prompt)}>
                                  <CornerDownLeft size={16} />
                                  {action.label}
                                </button>
                              ))}
                            </div>
                          </div>}
                          {m.id && gotAnswerFor === m.id && feedbackFor !== m.id && (
                            <Box
                              className="ta-answer-feedback"
                              sx={{ display: 'flex', flexWrap: 'wrap', gap: '6px', width: '100%' }}
                            >
                              <Typography component="span" sx={{ fontSize: 11, color: tokens.muted, width: '100%' }}>
                                بعد از جواب اولت چی شد؟ (اختیاری)
                              </Typography>
                              {[
                                ['text_hard', 'متن سخت خونده می‌شد'],
                                ['not_helpful', 'جواب کمک نکرد'],
                                ['not_enough_bamboo', 'بامبو کافی نبود'],
                                ['saw_error', 'خطا دیدم'],
                              ].map(([reason, label]) => (
                                <Box
                                  key={reason}
                                  component="button"
                                  type="button"
                                  disabled={feedbackBusy}
                                  onClick={() => {
                                    if (!m.id || feedbackBusy) return
                                    setFeedbackBusy(true)
                                    submitAnswerFeedback(reason, {
                                      session_id: sessionId ?? undefined,
                                      message_id: m.id,
                                    })
                                      .then(() => { setFeedbackFor(m.id!) })
                                      .catch(() => { toast.show('ثبت بازخورد ناموفق بود.') })
                                      .finally(() => setFeedbackBusy(false))
                                  }}
                                  sx={{
                                    px: '9px', py: '5px', borderRadius: '999px',
                                    border: `1px solid ${tokens.border}`,
                                    bgcolor: tokens.surface, color: tokens.muted,
                                    fontFamily: 'inherit', fontSize: 11, cursor: 'pointer',
                                  }}
                                >
                                  {label}
                                </Box>
                              ))}
                            </Box>
                          )}
                          {m.id && feedbackFor === m.id && (
                            <Typography component="span" sx={{ fontSize: 11, color: tokens.teal }}>
                              ممنون از بازخوردت!
                            </Typography>
                          )}
                        </>
                      )}
                      {m.author === 'ai' && m.suggested_roadmap && m.id ? (
                        <RoadmapSuggestionCard
                          sessionId={sessionId ?? ''}
                          messageId={m.id}
                          title={m.suggested_roadmap.title}
                          subject={m.suggested_roadmap.subject}
                          chapter={m.evidence?.sources?.[0]?.chapter}
                          status={m.suggested_roadmap.status ?? 'pending'}
                          roadmapId={m.suggested_roadmap.roadmap_id}
                          openCostSheet={costSheetFor === m.id}
                          onCostSheetOpened={() => setCostSheetFor(null)}
                          onUpdate={(patch) =>
                            setMessages((prev) => prev.map((mm) =>
                              mm.id === m.id
                                ? {
                                    ...mm,
                                    suggested_roadmap: mm.suggested_roadmap
                                      ? { ...mm.suggested_roadmap, ...patch }
                                      : mm.suggested_roadmap,
                                  }
                                : mm,
                            ))
                          }
                        />
                      ) : null}
                    </div>
                  </article>
                ))}
              </>
            )}
            {outgoing && (
              <article className={styles.question} aria-label="شما">
                {outgoingImage && <img className={styles.outgoingImage} src={tutorMediaUrl(outgoingImage)} alt="عکس ارسالی" />}
                {outgoing.text && <p>{outgoing.text}</p>}
              </article>
            )}
            {(turn.busy || converting) && (
              <div className={styles.answer}>
                <img src={pandaAvatar} alt="" />
                <StreamStatus phase={converting ? 'understanding' : 'thinking'} />
              </div>
            )}
          </div>
        </div>
        {showLatest && (
          <button type="button" className={styles.latest} aria-label="آخرین پیام" onClick={jumpToLatest}>
            <ArrowDown size={20} />
          </button>
        )}
      </div>

      <TutorSourcesSheet
        open={sourcesOpen}
        sources={activeSources}
        onClose={closeSources}
      />

      <TutorHistorySheet
        open={historyOpen}
        mode={historyMode}
        subjects={shownSubjects}
        field={user?.field}
        primary={primaryUser}
        activeSessionId={sessionId}
        reloadKey={historyKey}
        onClose={() => setHistoryOpen(false)}
        onModeChange={mode=>mode === 'new' ? newChat() : setHistoryMode(mode)}
        onPickSession={item=>{
          setHistoryOpen(false)
          nav('/app/tutor?session=' + encodeURIComponent(item.id))
        }}
        onPickSubject={subject=>{
          setHistoryOpen(false)
          if (subject !== selectedSubject && !sending) void turn.choose(subject)
        }}
        onDeleted={deleted=>{conversations.current.delete(JSON.stringify([user?.id,user?.grade,deleted]));if (deleted === sessionId) {clearLastTutorSession();newChat()}}}
      />
      <TurnPrompt turn={turn}/>
      {(sessionId || !id || loadingSession) && (
        <TutorComposer
          draft={outgoing ? '' : draft}
          draftRef={draftRef}
          onChange={updateDraft}
          onSend={() => { void send(draft) }}
          disabled={!sessionId || sending || primaryBlocked || loadingSession}
          offline={offline}
          image={outgoing ? { ...attachment, pendingImage: null } : attachment}
          voice={voice}
        />
      )}
    </Box>
  )
}
