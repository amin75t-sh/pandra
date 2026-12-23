import { Fragment, useCallback, useEffect, useRef, useState } from 'react'
import { Alert, Box, InputBase, Tooltip, Typography } from '@mui/material'
import { useNavigate } from 'react-router-dom'
import { tokens } from '../../theme/tokens'
import {
  APP_INLINE_GUTTER,
  BOTTOM_SAFE_AREA,
  FIXED_APP_SURFACE_WIDTH,
} from '../../theme/layout'
import { IconButton } from '../../shared/components/IconButton'
import { GeneratingLoader } from '../../shared/components/GeneratingLoader'
import { MarkdownText } from '../../shared/components/MarkdownText'
import { AppIcon } from '../../shared/icons/AppIcon'
import { useToast } from '../../shared/components/Toast'
import { TutorHistorySheet } from './components/TutorHistorySheet'
import { StreamStatus } from './components/StreamStatus'
import { createTypewriter } from './typewriter'
import { prepareTutorAnswer } from '../../shared/markdown/tutorReadability'
import { RoadmapSuggestionCard } from './components/RoadmapSuggestionCard'
import { BambooChip } from '../../shared/components/BambooChip'
import {
  refreshBambooBalance, useBambooBalance, useBambooPrice,
} from '../../shared/hooks/useBambooBalance'
import { submitAnswerFeedback, trackEvent } from '../../shared/api/analyticsApi'
import { QuizCard } from './components/QuizCard'
import { TutorSourcesSheet } from './components/TutorSourcesSheet'
import { ImageReadingCard } from './ImageReadingCard'
import { useVoiceInput } from '../../shared/voice/useVoiceInput'
import type { RecordedAudio } from '../../shared/voice/audioRecorder'
import { routeTranscript } from '../../shared/voice/transcript'
import { VoiceComposerBar, VoiceMicButton } from './components/VoiceComposerBar'
import { VoiceMessageBubble } from './components/VoiceMessageBubble'
import {
  fetchSubjects,
  listSessions,
  createSession,
  fetchSessionMessages,
  streamSessionMessage,
  sendMessage,
  uploadTutorImage,
  uploadTutorVoice,
  confirmReading,
  skipReading,
} from '../../shared/api/tutorApi'
import { ApiError, errorMessage } from '../../shared/api/client'
import type { SubjectInfo, ChatMessage, EvidenceSource, TutorUpload } from '../../shared/api/tutorApi'
import { useOnlineStatus } from '../../shared/hooks/useOnlineStatus'
import { useAuth } from '../../shared/hooks/useAuth'
import { fetchCapabilities } from '../../shared/api/authApi'
import {
  EMPTY_CAPABILITIES, clearPrimaryCaches, isPrimaryUser, visibleSubjects,
  type PrimaryCapabilities,
} from '../../shared/primary'
import { PrimaryButton } from '../../shared/components/Buttons'
import { useDocumentTitle } from '../../shared/hooks/useDocumentTitle'
import { useAsync } from '../../shared/hooks/useAsync'
import { getProfile } from '../../shared/api/accountApi'
import { avatarByIdOrDefault } from '../Profile/personalizationCatalog'
import {
  getChatDraft, saveChatDraft,
  saveLastTutorSession, clearLastTutorSession,
} from '../../utils/storage'
import { toFa } from '../../utils/faDigits'
import { todayFa, timeFa } from '../../utils/faDate'
import pandaChatHeader from '../../assets/mascot/panda-chat-header.webp'
import pandaAvatar from '../../assets/mascot/panda-avatar.webp'
import chatEmptyIcon from '../../assets/img/Timer/chat.webp'

/**
 * Chat message plus transient UI-only fields (not part of the API):
 * `streaming` while an AI reply is in flight, `sentAt` — the real client
 * wall-clock moment this message was created *in this session* (set at send
 * time / stream completion). Messages loaded from history have no `sentAt`
 * since the backend doesn't return per-message timestamps — we don't fabricate
 * a time for those, so only live-session messages show a clock. `phase` is
 * the stream's latest `status` (e.g. `searching`), shown until the first token.
 */
interface VoiceRetryState {
  capture: RecordedAudio
  image: TutorUpload | null
  voiceId?: string
  transcript?: string
}

type UiMsg = ChatMessage & {
  streaming?: boolean
  sentAt?: string
  phase?: string
  localId?: string
  voiceError?: string | null
  voiceRetry?: VoiceRetryState | null
}

/** How the connection badge reads for each real connection state. */
const STATUS_META = {
  online: { label: 'آنلاین', color: tokens.success1 },
  offline: { label: 'آفلاین', color: tokens.error1 },
  unreachable: { label: 'در دسترس نیست', color: tokens.amberText },
} as const

/** Theme-aware tooltip chrome — same inverse surface the toast uses. */
const HEADER_TOOLTIP_SX = {
  bgcolor: tokens.surfaceInverse,
  color: tokens.onSurfaceInverse,
  fontSize: 11,
  fontWeight: 700,
  borderRadius: '8px',
  px: '10px',
  py: '6px',
}

/** The composer row's height with a one-line message (matches the buttons). */
const COMPOSER_ROW_HEIGHT = 42
/** The message box grows up to this many lines, then scrolls inside. */
const COMPOSER_MAX_ROWS = 5

/** A touch-first device, whose on-screen Enter key should break the line. */
function isTouchKeyboard(): boolean {
  try {
    return window.matchMedia('(pointer: coarse)').matches
  } catch {
    return false
  }
}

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

/**
 * AI Teacher chat — subject-scoped. The student picks a subject (شیمی/فیزیک/
 * ریاضی/...) and each subject is its own conversation. The selected subject
 * travels to the backend on every message so the (currently stubbed) reply is
 * scoped to the right textbook — ready to be swapped for real per-subject RAG.
 */
export function TutorPage() {
  const nav = useNavigate()
  const toast = useToast()
  const { user } = useAuth()
  const primaryUser = isPrimaryUser(user)
  const [caps, setCaps] = useState<PrimaryCapabilities>(EMPTY_CAPABILITIES)
  const [capsStatus, setCapsStatus] = useState<'loading' | 'ok' | 'error'>('loading')
  const [subjects, setSubjects] = useState<SubjectInfo[]>([])
  const [selectedSubject, setSelectedSubject] = useState<string | null>(null)
  const [sessionId, setSessionId] = useState<string | null>(null)
  const [messages, setMessages] = useState<UiMsg[]>([])
  // Only the newest question is answerable: the backend grades the last quiz in
  // the session and nothing else (TutorService._pending_quiz), so an older card
  // must render read-only rather than posting an answer nobody will grade.
  const liveQuizIndex = messages.reduce(
    (found, m, i) => (m.quiz ? i : found), -1)
  const [draft, setDraft] = useState('')
  const [loadingSession, setLoadingSession] = useState(true)
  const [sending, setSending] = useState(false)
  // The staged attachment (uploaded, not yet sent) plus its in-flight upload
  // flag, and which pending reading card is mid confirm-reading request.
  const [pendingImage, setPendingImage] = useState<TutorUpload | null>(null)
  const [uploading, setUploading] = useState(false)
  const [confirming, setConfirming] = useState<string | null>(null)
  const fileInputRef = useRef<HTMLInputElement | null>(null)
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
  const bambooBalance = useBambooBalance()
  const messagePrice = useBambooPrice('tutor.message')
  const imagePrice = useBambooPrice('tutor.image_read')
  const areaRef = useRef<HTMLDivElement | null>(null)
  // The message box grows with what's typed (up to COMPOSER_MAX_ROWS lines);
  // whatever it adds over one line is added to the conversation's bottom
  // clearance, so the newest message never hides behind a taller composer.
  const composerFormRef = useRef<HTMLFormElement | null>(null)
  const draftBoxRef = useRef<HTMLDivElement | null>(null)
  const [composerExtra, setComposerExtra] = useState(0)
  // How far the fixed composer reaches above the chat area's bottom edge.
  // Only that overlap needs clearing inside the scroller — reserving a fixed
  // 164px left a blank tail you could scroll into with just a few messages.
  const [composerOverlap, setComposerOverlap] = useState(0)
  const connection = useOnlineStatus()
  const offline = connection !== 'online'
  const profileRes = useAsync(getProfile)
  const composerAvatar = avatarByIdOrDefault(profileRes.data?.avatarId)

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
  useEffect(() => { void loadCapabilities() }, [loadCapabilities, user?.id, user?.grade])
  useEffect(() => { void loadSubjects() }, [loadSubjects, user?.id, user?.grade])
  // Entering the tutor page is a funnel step for activation analytics.
  useEffect(() => { trackEvent('tutor_entered') }, [])
  // a primary learner with capabilities unavailable/off must not start a new
  // educational action; high-school V1 keeps working on a capabilities outage.
  const primaryBlocked = primaryUser && (
    capsStatus === 'error' || (capsStatus === 'ok' && !caps.primary_active)
  )
  const shownSubjects = primaryBlocked
    ? []
    : (primaryUser ? visibleSubjects(subjects, user) : subjects)

  // Restore whatever was left unsent for this session, and keep it saved as the
  // student types, so switching subjects or leaving the page never loses text.
  useEffect(() => {
    setDraft(sessionId ? getChatDraft(sessionId) : '')
  }, [sessionId])

  const updateDraft = useCallback(
    (text: string) => {
      setDraft(text)
      if (sessionId) saveChatDraft(sessionId, text)
    },
    [sessionId],
  )

  const blobUrlsRef = useRef<Set<string>>(new Set())
  const registerBlobUrl = useCallback((blob: Blob): string => {
    const url = URL.createObjectURL(blob)
    blobUrlsRef.current.add(url)
    return url
  }, [])
  const revokeBlobUrl = useCallback((url?: string | null) => {
    if (!url || !blobUrlsRef.current.has(url)) return
    URL.revokeObjectURL(url)
    blobUrlsRef.current.delete(url)
  }, [])
  const revokeAllBlobUrls = useCallback(() => {
    for (const url of blobUrlsRef.current) URL.revokeObjectURL(url)
    blobUrlsRef.current.clear()
  }, [])

  useEffect(() => revokeAllBlobUrls, [revokeAllBlobUrls])

  // Account/grade switch: drop subject cache, remembered chat id, drafts and
  // temporary image URLs so nothing from the old scope leaks into the new one.
  const scopeKeyRef = useRef<string>('')
  useEffect(() => {
    const key = `${user?.id ?? ''}:${user?.grade ?? ''}`
    if (scopeKeyRef.current && scopeKeyRef.current !== key) {
      revokeAllBlobUrls()
      clearLastTutorSession()
      clearPrimaryCaches()
      setSessionId(null)
      setSelectedSubject(null)
      setMessages([])
      setPendingImage(null)
      void loadCapabilities()
      void loadSubjects()
    }
    scopeKeyRef.current = key
  }, [user?.id, user?.grade, revokeAllBlobUrls, loadCapabilities, loadSubjects])

  const voice = useVoiceInput({
    enabled: !!sessionId && !sending,
    offline,
    onCaptured: (capture) => void sendVoice(capture),
    toast: (message) => toast.show(message),
  })

  const closeSources = useCallback(() => {
    setSourcesOpen(false)
    setActiveSources([])
  }, [])

  // Jump straight to the newest message when a conversation opens, the way
  // ChatGPT does; follow later messages smoothly.
  const scrollBehaviorRef = useRef<ScrollBehavior>('auto')
  useEffect(() => {
    scrollBehaviorRef.current = 'auto'
  }, [sessionId])
  useEffect(() => {
    const area = areaRef.current
    if (!area) return
    area.scrollTo({ top: area.scrollHeight, behavior: scrollBehaviorRef.current })
    scrollBehaviorRef.current = 'smooth'
  }, [messages])

  // The fixed composer overlaps the scroller by a variable amount (quick
  // actions, a multi-line draft, the safe area). Measure that overlap and
  // reserve only what it covers, so a short conversation has nothing to
  // scroll into.
  useEffect(() => {
    const area = areaRef.current
    const composer = composerFormRef.current
    if (!area || !composer) return
    const measure = () => {
      const overlap = composer.getBoundingClientRect().top - area.getBoundingClientRect().bottom
      setComposerOverlap(Math.max(0, Math.ceil(overlap)))
    }
    measure()
    window.addEventListener('resize', measure)
    window.visualViewport?.addEventListener('resize', measure)
    const observer = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(measure)
    observer?.observe(composer)
    return () => {
      window.removeEventListener('resize', measure)
      window.visualViewport?.removeEventListener('resize', measure)
      observer?.disconnect()
    }
  }, [sessionId])

  useEffect(() => {
    const box = draftBoxRef.current
    if (!box || typeof ResizeObserver === 'undefined') return
    const observer = new ResizeObserver(() => {
      setComposerExtra(Math.max(0, box.offsetHeight - COMPOSER_ROW_HEIGHT))
    })
    observer.observe(box)
    return () => observer.disconnect()
  }, [])

  // A taller composer (or a newly measured overlap) keeps the thread pinned
  // to its newest message.
  useEffect(() => {
    const area = areaRef.current
    if (area) area.scrollTop = area.scrollHeight
  }, [composerExtra, composerOverlap])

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

  /** Open an existing conversation. The subject comes from the caller because
   * `fetchSessionMessages` returns only messages — without it the header's
   * locked-subject chip would blank out on every chat opened from history. */
  const openSession = useCallback(async (id: string, subject: string) => {
    setLoadingSession(true)
    setSourcesOpen(false)
    setActiveSources([])
    try {
      const { messages: msgs } = await fetchSessionMessages(id)
      setSessionId(id)
      setSelectedSubject(subject)
      setMessages(msgs)
      saveLastTutorSession(id)
      setHistoryOpen(false)
    } catch (e: unknown) {
      // a stale remembered id 404s — forget it rather than stranding the page
      clearLastTutorSession()
      toast.show(errorMessage(e, 'باز کردن گفتگو ناموفق بود.'))
    } finally {
      setLoadingSession(false)
    }
  }, [toast])

  /** Start (or reuse the newest empty) conversation for a subject. */
  const startChat = useCallback(async (subject: string) => {
    if (primaryBlocked) {
      toast.show('امکانات پایه‌های دبستان برای این حساب در حال حاضر فعال نیست.')
      return
    }
    setLoadingSession(true)
    try {
      const session = await createSession(subject)
      setSessionId(session.id)
      setSelectedSubject(session.subject)
      const { messages: msgs } = await fetchSessionMessages(session.id)
      setMessages(msgs)
      saveLastTutorSession(session.id)
      setHistoryOpen(false)
      setHistoryMode('list')
    } catch (e: unknown) {
      toast.show(errorMessage(e, 'ساخت گفتگو ناموفق بود.'))
    } finally {
      setLoadingSession(false)
    }
  }, [toast, primaryBlocked])

  /** Refetch this session's messages from the server. Used after an action
   * whose effect on the transcript is easier to re-fetch than to patch onto
   * local state by hand — a confirmed/skipped image reading changes the
   * card's own status *and* appends a new answer message in one round trip,
   * same shape `openSession`/`startChat` already fetch on load. */
  const reloadMessages = useCallback(async () => {
    if (!sessionId) return
    const { messages: msgs } = await fetchSessionMessages(sessionId)
    setMessages(msgs)
  }, [sessionId])

  // First thing the student sees on entering the chat page: the subject
  // picker, so every visit starts a blank chat instead of resuming wherever
  // they left off. Older conversations stay reachable through the history
  // sheet (the menu icon), not by auto-restoring one here.
  useEffect(() => {
    setLoadingSession(false)
    setHistoryMode('new')
    setHistoryOpen(true)
  }, [])

  // Deleting the open conversation drops to the newest remaining one (or the
  // empty state when none is left, or the refetch itself fails).
  const handleDeleted = useCallback((deletedId: string) => {
    if (deletedId !== sessionId) return
    clearLastTutorSession()
    setSessionId(null)
    setSelectedSubject(null)
    setMessages([])
    listSessions()
      .then((r) => {
        const next = r.sessions[0]
        if (next) void openSession(next.id, next.subject)
      })
      .catch(() => { /* stay on the empty state */ })
  }, [sessionId, openSession])

  async function send(text: string) {
    const clean = text.trim()
    if (!clean || !sessionId || sending || primaryBlocked) return
    if (offline) {
      toast.show('برای ارسال پیام باید آنلاین باشی.')
      return
    }
    // A pending reading card claims the next message server-side (see
    // TutorService._apply_reading_correction): this text may be a correction
    // that just resolved it. Captured before the send so the closure isn't
    // reading stale state once the request comes back.
    const hadPendingReading = messages.some((m) => m.image_reading?.status === 'pending')
    // optimistic user bubble + a streaming AI placeholder (tracked by streamId)
    const streamId = `s-${Date.now()}`
    const userMsg: UiMsg = { author: 'user', text: clean, sentAt: new Date().toISOString() }
    const aiMsg: UiMsg = { author: 'ai', text: '', streaming: true, session_id: streamId }
    setMessages((prev) => [...prev, userMsg, aiMsg])
    // Only drop the saved draft once the message is genuinely in flight; the
    // error path below puts it straight back.
    updateDraft('')
    setSending(true)
    const patch = (fn: (m: UiMsg) => UiMsg) =>
      setMessages((prev) => prev.map((m) => (m.session_id === streamId ? fn(m) : m)))
    const typer = createTypewriter((chunk) => patch((m) => ({ ...m, text: m.text + chunk })))
    // Set on `done`: resolves once the typewriter caught up and the saved
    // message replaced the bubble. `sending` stays on until then.
    let finalized: Promise<void> | null = null
    let settled = false
    let firstTokenAt: string | null = null
    try {
      await streamSessionMessage(sessionId, clean, {
        onStatus: (phase) => patch((m) => ({ ...m, phase })),
        onToken: (delta) => {
          if (!firstTokenAt) firstTokenAt = new Date().toISOString()
          typer.push(delta)
        },
        onDone: ({ ai }) => {
          settled = true
          // `done` lands right behind the last token: let the typewriter finish
          // that text first, then swap in the saved message (which may differ —
          // a withheld answer is replaced wholesale).
          finalized = typer.finish().then(() => {
            const shownSession = ai.session_id ?? sessionId ?? undefined
            if (ai.id) {
              // Start/complete sighting of this exact answer; the server
              // dedupes by (learner, message, phase), so history reloads and
              // repeated renders never count it again.
              trackEvent('answer_display_started', {
                session_id: shownSession, message_id: ai.id,
                ...(firstTokenAt ? { occurred_at: firstTokenAt } : {}),
              })
              trackEvent('answer_display_completed', {
                session_id: shownSession, message_id: ai.id,
              })
            }
            patch((m) => ({
              ...ai,
              session_id: ai.session_id ?? m.session_id,
              streaming: false,
              sentAt: new Date().toISOString(),
              suggested_roadmap: ai.suggested_roadmap
                ? {
                    ...ai.suggested_roadmap,
                    status: ai.suggested_roadmap.status ?? 'pending',
                  }
                : null,
            }))
            // The answer was just charged: the header shows the new balance.
            refreshBambooBalance()
            if (ai.id && ai.suggested_roadmap?.reason_code === 'user_request'
              && (ai.suggested_roadmap.status ?? 'pending') === 'pending') {
              setCostSheetFor(ai.id)
            }
            // Message persisted — the history sheet's ordering/title/preview
            // are now stale; bump so it refetches next time it opens.
            setHistoryKey((k) => k + 1)
            // This text resolved a pending reading card server-side (it was a
            // correction) — the card's own status changed beyond what the
            // streamed `ai` message carries, so refetch the whole transcript
            // rather than leaving the old card's confirm/skip buttons live.
            if (hadPendingReading) void reloadMessages()
          })
        },
        onError: (msg, code) => {
          settled = true
          typer.stop()
          trackEvent('send_error', {
            session_id: sessionId ?? undefined,
            meta: { error_code: code ?? 'STREAM_ERROR' },
          })
          setMessages((prev) => prev.filter((m) => m !== userMsg && m.session_id !== streamId))
          // Give the text back rather than losing it.
          updateDraft(clean)
          // A spent quota or an out-of-plan feature can never be fixed by
          // retrying the exact same request — the quota doesn't reset until
          // `resets_at` and PLAN_REQUIRED never resolves on its own — so
          // don't offer an impossible retry button. Nor repeat the message:
          // the paywall sheet PAYMENT_REQUIRED_EVENT just opened leads with it.
          if (code !== 'PLAN_REQUIRED' && code !== 'QUOTA_EXCEEDED') {
            toast.showRetry(msg, () => void send(clean))
          }
        },
      })
      await finalized
    } finally {
      // A stream that closed without `done`/`error` keeps every word it sent.
      if (!settled) typer.flush()
      setSending(false)
    }
  }

  function removeFailedVoice(msg: UiMsg) {
    revokeBlobUrl(msg.voice_url)
    if (msg.voiceRetry?.image && !pendingImage) {
      setPendingImage(msg.voiceRetry.image)
    }
    setMessages((prev) => prev.filter((m) => (msg.localId ? m.localId !== msg.localId : m !== msg)))
  }

  /**
   * Telegram-style voice turn: shows the voice bubble + AI «در حال درک سؤال…»
   * immediately on release, while local tinyasr transcription and compressed
   * audio upload run silently in parallel behind the scenes.
   */
  async function sendVoice(
    capture: RecordedAudio,
    retry?: { localId: string; image: TutorUpload | null; voiceId?: string; transcript?: string },
  ) {
    if (!sessionId || sending) return
    if (offline) {
      setSending(true)
      try {
        const raw = await voice.transcribe(capture.pcm)
        const route = routeTranscript({ text: raw, online: false, hasImage: !!pendingImage })
        if (route.kind === 'empty') {
          toast.show('صدایی تشخیص داده نشد.')
        } else {
          updateDraft(route.text)
          toast.show('متن ذخیره شد؛ با وصل شدن اینترنت ارسال کنید.')
        }
      } catch {
        toast.show('تبدیل صدا ناموفق بود.')
      } finally {
        setSending(false)
      }
      return
    }

    const image = retry ? retry.image : pendingImage
    if (!retry && image) setPendingImage(null)

    const hadPendingReading = messages.some((m) => m.image_reading?.status === 'pending')
    const localId = retry?.localId ?? `v-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`
    const streamId = `s-${Date.now()}`
    const localBlobUrl = !retry && capture.audioBlob ? registerBlobUrl(capture.audioBlob) : null

    const aiMsg: UiMsg = {
      author: 'ai',
      text: '',
      streaming: true,
      phase: 'understanding',
      session_id: streamId,
    }
    if (retry) {
      setMessages((prev) => [
        ...prev.map((m) =>
          m.localId === localId ? { ...m, voiceError: null, voiceRetry: null } : m,
        ),
        aiMsg,
      ])
    } else {
      const userMsg: UiMsg = {
        author: 'user',
        localId,
        text: '',
        attachment_url: image?.url ?? null,
        voice_url: localBlobUrl,
        voice_duration_ms: capture.durationMs,
        voice_waveform: capture.waveform,
        sentAt: new Date().toISOString(),
      }
      setMessages((prev) => [...prev, userMsg, aiMsg])
    }

    setSending(true)
    const patchUser = (fn: (m: UiMsg) => UiMsg) =>
      setMessages((prev) => prev.map((m) => (m.localId === localId ? fn(m) : m)))
    const patchAi = (fn: (m: UiMsg) => UiMsg) =>
      setMessages((prev) => prev.map((m) => (m.session_id === streamId ? fn(m) : m)))
    const failBubble = (message: string, retryState: VoiceRetryState | null) => {
      setMessages((prev) =>
        prev
          .filter((m) => m.session_id !== streamId)
          .map((m) =>
            m.localId === localId ? { ...m, voiceError: message, voiceRetry: retryState } : m,
          ),
      )
    }

    let cleanText = retry?.transcript ?? ''
    let voiceId = retry?.voiceId
    try {
      const [transcribeRes, uploadRes] = await Promise.allSettled([
        cleanText ? Promise.resolve(cleanText) : voice.transcribe(capture.pcm),
        voiceId
          ? Promise.resolve({ voice_id: voiceId, url: null as string | null })
          : capture.audioBlob
            ? uploadTutorVoice(capture.audioBlob, capture.durationMs, capture.waveform)
            : Promise.resolve(null),
      ])

      if (uploadRes.status === 'fulfilled' && uploadRes.value) {
        voiceId = uploadRes.value.voice_id
      }
      if (transcribeRes.status === 'rejected') {
        failBubble('تبدیل صدا ناموفق بود.', { capture, image, voiceId })
        return
      }
      const route = routeTranscript({
        text: transcribeRes.value,
        online: true,
        hasImage: !!image,
      })
      if (route.kind === 'empty') {
        failBubble('صدایی تشخیص داده نشد.', null)
        return
      }
      cleanText = route.text
      patchUser((m) => ({ ...m, text: cleanText }))

      if (uploadRes.status === 'rejected') {
        const err = uploadRes.reason
        const nonRetryable =
          err instanceof ApiError &&
          (err.status === 402 || err.code === 'PLAN_REQUIRED' || err.code === 'QUOTA_EXCEEDED')
        failBubble(
          errorMessage(err, 'آپلود ویس ناموفق بود.'),
          nonRetryable ? null : { capture, image, transcript: cleanText },
        )
        return
      }

      if (image) {
        try {
          await sendMessage(sessionId, cleanText, image.attachment_id, voiceId)
          await reloadMessages()
          setHistoryKey((k) => k + 1)
        } catch (e: unknown) {
          trackEvent('send_error', {
            session_id: sessionId ?? undefined,
            meta: {
              error_code: e instanceof ApiError && e.details?.scope === 'credits'
                ? 'INSUFFICIENT_CREDITS'
                : (e instanceof ApiError ? e.code : 'SEND_ERROR'),
            },
          })
          const nonRetryable = e instanceof ApiError && e.status === 402
          failBubble(
            errorMessage(e, 'ارسال پیام صوتی ناموفق بود.'),
            nonRetryable ? null : { capture, image, voiceId, transcript: cleanText },
          )
        }
        return
      }

      const typer = createTypewriter((chunk) => patchAi((m) => ({ ...m, text: m.text + chunk })))
      let finalized: Promise<void> | null = null
      let settled = false
      let firstTokenAt: string | null = null
      try {
        await streamSessionMessage(
          sessionId,
          cleanText,
          {
            onStatus: (phase) => patchAi((m) => ({ ...m, phase })),
            onToken: (delta) => {
              if (!firstTokenAt) firstTokenAt = new Date().toISOString()
              typer.push(delta)
            },
            onDone: ({ user, ai }) => {
              settled = true
              patchUser((m) => ({
                ...m,
                id: user.id ?? m.id,
                text: user.text || m.text,
                // Keep the in-memory blob URL during this session so active
                // playback never glitches; history reloads use user.voice_url.
                voice_url: m.voice_url ?? user.voice_url ?? null,
                voice_duration_ms: user.voice_duration_ms ?? m.voice_duration_ms,
                voice_waveform: user.voice_waveform ?? m.voice_waveform,
              }))
              finalized = typer.finish().then(() => {
                if (ai.id) {
                  const shownSession = ai.session_id ?? sessionId ?? undefined
                  trackEvent('answer_display_started', {
                    session_id: shownSession, message_id: ai.id,
                    ...(firstTokenAt ? { occurred_at: firstTokenAt } : {}),
                  })
                  trackEvent('answer_display_completed', {
                    session_id: shownSession, message_id: ai.id,
                  })
                }
                patchAi((m) => ({
                  ...ai,
                  session_id: ai.session_id ?? m.session_id,
                  streaming: false,
                  sentAt: new Date().toISOString(),
                  suggested_roadmap: ai.suggested_roadmap
                    ? {
                        ...ai.suggested_roadmap,
                        status: ai.suggested_roadmap.status ?? 'pending',
                      }
                    : null,
                }))
                refreshBambooBalance()
                if (
                  ai.id &&
                  ai.suggested_roadmap?.reason_code === 'user_request' &&
                  (ai.suggested_roadmap.status ?? 'pending') === 'pending'
                ) {
                  setCostSheetFor(ai.id)
                }
                setHistoryKey((k) => k + 1)
                if (hadPendingReading) void reloadMessages()
              })
            },
            onError: (msg, code) => {
              settled = true
              typer.stop()
              trackEvent('send_error', {
                session_id: sessionId ?? undefined,
                meta: { error_code: code ?? 'STREAM_ERROR' },
              })
              const nonRetryable = code === 'PLAN_REQUIRED' || code === 'QUOTA_EXCEEDED'
              failBubble(
                msg,
                nonRetryable ? null : { capture, image, voiceId, transcript: cleanText },
              )
            },
          },
          { voiceId },
        )
        await finalized
      } finally {
        if (!settled) typer.flush()
      }
    } finally {
      setSending(false)
    }
  }

  /** Send the staged image (plus optional caption) through the non-streaming
   * path — the reading is short structured JSON, not a token stream, and
   * `/messages/stream` rejects `attachment_id` outright. An empty caption is
   * valid: it means «توضیحش بده». */
  async function sendImage(text: string) {
    if (!sessionId || !pendingImage || sending || primaryBlocked) return
    if (offline) {
      toast.show('برای ارسال پیام باید آنلاین باشی.')
      return
    }
    const clean = text.trim()
    const image = pendingImage
    setPendingImage(null)
    updateDraft('')
    setSending(true)
    // Optimistic pair, same shape as send(): the image (from the upload we
    // already have) plus a typing placeholder while the reading comes back.
    const streamId = `s-${Date.now()}`
    const userMsg: UiMsg = {
      author: 'user', text: clean, attachment_url: image.url,
      sentAt: new Date().toISOString(),
    }
    const aiMsg: UiMsg = { author: 'ai', text: '', streaming: true, session_id: streamId }
    setMessages((prev) => [...prev, userMsg, aiMsg])
    try {
      await sendMessage(sessionId, clean, image.attachment_id)
      // The response is the pending reading card, not a token stream — refetch
      // rather than trying to patch the optimistic pair by hand.
      await reloadMessages()
      setHistoryKey((k) => k + 1)
    } catch (e: unknown) {
      trackEvent('send_error', {
        session_id: sessionId ?? undefined,
        meta: {
          error_code: e instanceof ApiError && e.details?.scope === 'credits'
            ? 'INSUFFICIENT_CREDITS'
            : (e instanceof ApiError ? e.code : 'SEND_ERROR'),
        },
      })
      setMessages((prev) => prev.filter((m) => m !== userMsg && m.session_id !== streamId))
      // Give the image and caption back rather than losing the upload.
      setPendingImage(image)
      updateDraft(clean)
      // A 402 already opened the paywall sheet, which says the same thing.
      if (!(e instanceof ApiError && e.status === 402)) {
        toast.show(errorMessage(e, 'ارسال عکس ناموفق بود.'))
      }
    } finally {
      setSending(false)
    }
  }

  // Follow-ups belong to the newest answer only: buttons under an old answer
  // read as acting on it, but they would act on the conversation's end.
  const lastAiIndex = messages.reduce((last, m, idx) => (m.author === 'ai' ? idx : last), -1)
  const lastAiHasActions = Boolean(messages[lastAiIndex]?.next_actions?.length)
  const emptyChat = Boolean(sessionId) && messages.length === 0
  // One row of suggestions above the composer, never two: starters for an
  // empty chat, generic follow-ups only when the answer brought none.
  const samplePrompt = sampleQuestionFor(selectedSubject)
  const quickActions: Array<{ label: string; prompt: string; insertOnly?: boolean }> = emptyChat
    ? [
        { label: `نمونه: ${samplePrompt}`, prompt: samplePrompt, insertOnly: true },
      ]
    : lastAiHasActions
      ? []
      : primaryUser
        ? [
            { label: 'یه مثال دیگه بزن', prompt: 'یه مثال دیگه بزن' },
            { label: 'این بخش رو ساده‌تر بگو', prompt: 'این بخش رو ساده‌تر بگو' },
          ]
        : [
            { label: 'یه مثال دیگه بزن', prompt: 'یه مثال دیگه بزن' },
            { label: 'این بخش رو ساده‌تر بگو', prompt: 'این بخش رو ساده‌تر بگو' },
            { label: 'نمونه سؤال بده', prompt: 'یک نمونه سؤال از این مبحث بده' },
          ]

  // A user message carries no `image_reading` of its own — only the AI card
  // that follows it does. Detect "this user message had an image" from that
  // neighbour so the 30-day-expired placeholder can render without a request.
  function wasImageMessage(index: number): boolean {
    return Boolean(messages[index + 1]?.image_reading)
  }

  return (
    // AppLayout wraps this route in <main> with pt:20px + pb:140px (see the
    // router's tutor route) — that 160px was left out of the old "- 40px"
    // figure here, so this box was always at least 120px taller than the
    // viewport and forced a scrollbar even on an empty chat.
    <Box sx={{ display: 'flex', flexDirection: 'column', minHeight: 'calc(100svh - 160px)' }}>
      {primaryBlocked && (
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
      {/* Teacher identity header — flat, ChatGPT-like: one row, a circular
          avatar with presence, ghost icon controls, and the subject as a
          small picker chip beside the status instead of its own row. */}
      <Box
        className="ta-teacher-header"
        sx={{
          display: 'flex',
          alignItems: 'center',
          gap: '8px',
          mx: `calc(-1 * ${APP_INLINE_GUTTER})`,
          mt: '-20px',
          mb: '16px',
          px: APP_INLINE_GUTTER,
          py: '10px',
          minHeight: 64,
          bgcolor: tokens.bg,
          // Sticky (not fixed): keeps its normal-flow slot — including the
          // negative margins that bleed it to the column's edges — and only
          // clamps to the viewport top once scrolled past. Mirrors AppHeader.
          position: 'sticky',
          top: 0,
          zIndex: 10,
          overflowX: 'hidden',
          // Underline is inset to the header's own content padding instead
          // of running edge-to-edge with the bled background.
          '&::after': {
            content: '""',
            position: 'absolute',
            insetInlineStart: APP_INLINE_GUTTER,
            insetInlineEnd: APP_INLINE_GUTTER,
            bottom: 0,
            height: '1px',
            backgroundColor: tokens.border,
          },
        }}
      >
        <IconButton
          icon="back"
          aria-label="بازگشت"
          variant="plain"
          onClick={() => nav(-1)}
          sx={{
            width: 32, height: 32, borderRadius: '8px', color: tokens.muted,
            '&:hover': { bgcolor: tokens.surfaceSunk },
          }}
        />
        <Box sx={{ position: 'relative', width: 34, height: 34, flex: 'none' }}>
          <Box
            component="img"
            src={pandaChatHeader}
            alt=""
            sx={{
              display: 'block', width: 34, height: 34, borderRadius: '50%',
              objectFit: 'cover', bgcolor: tokens.surfaceSunk,
            }}
          />
          <Box
            sx={{
              position: 'absolute', insetInlineStart: '-1px', bottom: '-1px',
              width: 10, height: 10, borderRadius: '50%',
              bgcolor: tokens.success,
              boxShadow: `0 0 0 2px ${tokens.bg}`,
            }}
          />
        </Box>
        <Box sx={{ display: 'flex', flexDirection: 'column', gap: '2px', minWidth: 0 }}>
          <Typography
            component="h1"
            sx={{
              m: 0, fontSize: 15, fontWeight: 600, lineHeight: 1.2, color: tokens.fg,
              whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis',
            }}
          >
            پاندرابات
          </Typography>
          <Box sx={{ display: 'flex', alignItems: 'center', gap: '7px', minWidth: 0 }}>
            <Box
              component="span"
              role="status"
              sx={{
                display: 'flex', alignItems: 'center', gap: '4px', flex: 'none',
                fontSize: 12, color: tokens.muted, whiteSpace: 'nowrap',
                '&::before': {
                  content: '""',
                  width: 6,
                  height: 6,
                  borderRadius: '50%',
                  backgroundColor: STATUS_META[connection].color,
                },
              }}
            >
              {STATUS_META[connection].label}
            </Box>
            {selectedSubject && (
              <Box
                component="button"
                type="button"
                aria-label={`تغییر درس (${selectedSubject})`}
                onClick={() => { setHistoryMode('new'); setHistoryOpen(true) }}
                sx={{
                  display: 'inline-flex', alignItems: 'center', gap: '2px',
                  height: 23, px: '7px', minWidth: 0, maxWidth: 96,
                  border: 0, borderRadius: '8px',
                  bgcolor: tokens.surfaceSunk, color: tokens.muted,
                  fontFamily: 'inherit', fontSize: 11.5, fontWeight: 500,
                  cursor: 'pointer',
                  '&:hover': { bgcolor: tokens.neutral4 },
                  '&:focus-visible': { outline: `2px solid ${tokens.accent}`, outlineOffset: 2 },
                }}
              >
                <Box component="span" sx={{ minWidth: 0, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                  {selectedSubject}
                </Box>
                <AppIcon name="chevronDown" sx={{ flex: 'none', color: tokens.faint, '& svg': { width: 11, height: 11 } }} />
              </Box>
            )}
          </Box>
        </Box>
        <Box sx={{ marginInlineStart: 'auto', display: 'flex', alignItems: 'center', gap: '2px', flex: 'none' }}>
          <BambooChip tone="light" />
          <Tooltip title="گفتگوی جدید" placement="top" arrow slotProps={{ tooltip: { sx: HEADER_TOOLTIP_SX }, arrow: { sx: { color: tokens.surfaceInverse } } }}>
            <span>
              <IconButton
                icon="plus"
                aria-label="گفتگوی جدید"
                variant="plain"
                onClick={() => { setHistoryMode('new'); setHistoryOpen(true) }}
                sx={{ width: 34, height: 34, borderRadius: '8px', '&:hover': { bgcolor: tokens.surfaceSunk } }}
              />
            </span>
          </Tooltip>
          <Tooltip title="گفتگوهای من" placement="top" arrow slotProps={{ tooltip: { sx: HEADER_TOOLTIP_SX }, arrow: { sx: { color: tokens.surfaceInverse } } }}>
            <span>
              <IconButton
                icon="menu"
                aria-label="گفتگوهای من"
                variant="plain"
                onClick={() => { setHistoryMode('list'); setHistoryOpen(true) }}
                sx={{ width: 34, height: 34, borderRadius: '8px', '&:hover': { bgcolor: tokens.surfaceSunk } }}
              />
            </span>
          </Tooltip>
        </Box>
      </Box>

      {/* Conversation */}
      <Box
        ref={areaRef}
        className="ta-chat-area"
        aria-live="polite"
        sx={{
          display: 'flex',
          flex: 1,
          flexDirection: 'column',
          gap: '12px',
          // Only the composer's measured overlap is needed once there's a
          // message list — the empty state has nothing to scroll and
          // shouldn't reserve that space.
          pb: sessionId ? `${composerOverlap + 12}px` : BOTTOM_SAFE_AREA,
          overflowY: 'auto',
        }}
      >
        {loadingSession ? (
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
            {/* هنوز درسی انتخاب نکردی. یک درس انتخاب کن تا پاندرابات باهات شروع کنه به گفتگو. */}
            <Box
              component="button"
              type="button"
              onClick={() => { setHistoryMode('new'); setHistoryOpen(true) }}
              sx={{
                display: 'block', mt: '14px', mx: 'auto', px: '18px', py: '10px',
                border: 'none', borderRadius: '12px', bgcolor: tokens.tealDark,
                color: tokens.accentOn, fontFamily: 'inherit', fontSize: 13,
                fontWeight: 800, cursor: 'pointer',
              }}
            >
              انتخاب درس
            </Box>
          </Box>
        ) : (
          <>
            {messages.length > 0 && (
              <Typography sx={{ textAlign: 'center', color: tokens.muted, fontSize: 11.5, mb: '2px' }}>
                {todayFa()}
              </Typography>
            )}
            {messages.map((m, i) => (
              <Fragment key={i}>
                <Box
                  className={`ta-message ta-message--${m.author}`}
                  sx={{
                    animation: 'ta-rise .35s ease both',
                    // Both sides sit on the visual right (the RTL inline-start).
                    alignSelf: 'flex-start',
                    display: 'flex',
                    alignItems: 'flex-start',
                    gap: m.author === 'ai' ? '9px' : 0,
                    maxWidth: m.author === 'ai' ? '100%' : '86%',
                    minWidth: 0,
                    fontSize: 13,
                    // The answer is plain text on the page with the panda
                    // alongside it, not a white card; the student's message is
                    // the soft grey bubble.
                    ...(m.author === 'ai'
                      ? { color: tokens.fg }
                      : {
                          p: '10px 14px',
                          borderRadius: '18px',
                          borderEndStartRadius: '6px',
                          bgcolor: tokens.surfaceSunk,
                          color: tokens.fg,
                        }),
                  }}
                >
                  {m.author === 'ai' && (
                    <Box
                      component="img"
                      src={pandaAvatar}
                      alt=""
                      sx={{
                        width: 26, height: 26, borderRadius: '50%', objectFit: 'cover',
                        flex: 'none', mt: '1px',
                      }}
                    />
                  )}
                  <Box sx={{ minWidth: 0, flex: m.author === 'ai' ? 1 : undefined }}>
                    {m.author === 'ai' && m.streaming && !m.text ? (
                      <StreamStatus phase={m.phase} />
                    ) : m.author === 'ai' && m.image_reading ? (
                      // m.text is a plain-text fallback of this same card, kept
                      // for clients that don't render image_reading — shown here
                      // it would just repeat the reading, so skip it.
                      <ImageReadingCard
                        reading={m.image_reading}
                        sessionSubject={selectedSubject ?? ''}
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
                        <MarkdownText citations sx={{ fontSize: 13 }}>
                          {[prepareTutorAnswer(m.text, m.evidence?.sources?.length ?? 0),
                            m.suggested_roadmap?.closing_line].filter(Boolean).join('\n\n')}
                        </MarkdownText>
                      </Box>
                    ) : (
                      <>
                        {m.attachment_url ? (
                          <Box
                            component="img"
                            src={m.attachment_url}
                            alt="عکس ارسالی"
                            sx={{
                              // Tall enough that a photographed textbook page or
                              // chart is scannable against its own verbatim
                              // chips in the reading card below — the whole
                              // point of showing those chips is to check them
                              // against a picture the student can actually read.
                              display: 'block', maxWidth: '100%', maxHeight: 360,
                              borderRadius: '10px',
                              mb: m.text || m.voice_url || m.voiceError ? '8px' : 0,
                            }}
                          />
                        ) : wasImageMessage(i) ? (
                          // Retention removed the file after 30 days; the
                          // reading and its answer stay.
                          <Typography
                            sx={{
                              m: 0, mb: m.text || m.voice_url || m.voiceError ? '8px' : 0,
                              fontSize: 11.5, fontStyle: 'italic', opacity: 0.75,
                            }}
                          >
                            تصویر پس از ۳۰ روز حذف شده است.
                          </Typography>
                        ) : null}
                        {m.voice_url || m.voiceError ? (
                          <VoiceMessageBubble
                            url={m.voice_url}
                            durationMs={m.voice_duration_ms}
                            waveform={m.voice_waveform}
                            transcript={m.text}
                            error={m.voiceError}
                            onRetry={
                              m.voiceRetry && m.localId
                                ? () =>
                                    void sendVoice(m.voiceRetry!.capture, {
                                      localId: m.localId!,
                                      image: m.voiceRetry!.image,
                                      voiceId: m.voiceRetry!.voiceId,
                                      transcript: m.voiceRetry!.transcript,
                                    })
                                : undefined
                            }
                            onDelete={m.voiceError ? () => removeFailedVoice(m) : undefined}
                          />
                        ) : (
                          m.text && (
                            <Typography component="p" sx={{ m: 0, whiteSpace: 'pre-wrap' }}>
                              {m.text}
                            </Typography>
                          )
                        )}
                      </>
                    )}
                  </Box>
                </Box>
                {m.author === 'ai' && m.quiz?.options?.length ? (
                  <Box sx={{ alignSelf: 'flex-start', maxWidth: '86%', width: '86%', mt: '-4px' }}>
                    <QuizCard
                      quiz={m.quiz}
                      live={i === liveQuizIndex}
                      disabled={sending || offline}
                      onAnswer={(option) => void send(option)}
                    />
                  </Box>
                ) : null}
                {m.author === 'ai'
                  && m.answer_meta?.grounding_status === 'unsupported' ? (
                  <Box
                    sx={{
                      alignSelf: 'flex-start', maxWidth: '86%', mt: '-4px',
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
                {m.sentAt && (
                  <Typography
                    sx={{
                      alignSelf: 'flex-start',
                      color: tokens.muted, fontSize: 11, mt: '-8px',
                    }}
                  >
                    {timeFa(m.sentAt)}
                  </Typography>
                )}
                {m.author === 'ai' && m.evidence?.sources?.length
                  && m.answer_meta?.grounding_status !== 'unsupported' ? (
                  <Box sx={{ alignSelf: 'flex-start', mt: '-6px', maxWidth: '86%' }}>
                    <Box
                      component="button"
                      type="button"
                      aria-label={`نمایش ${toFa(m.evidence.sources.length)} مرجع این پاسخ`}
                      onClick={() => {
                        setActiveSources(m.evidence?.sources ?? [])
                        setSourcesOpen(true)
                      }}
                      sx={{
                        display: 'inline-flex',
                        alignItems: 'center',
                        gap: '6px',
                        px: '10px',
                        py: '7px',
                        border: `1px solid ${tokens.border}`,
                        borderRadius: '999px',
                        bgcolor: tokens.surface,
                        color: tokens.accent,
                        fontFamily: 'inherit',
                        fontSize: 11.5,
                        fontWeight: 750,
                        cursor: 'pointer',
                        '&:hover': { borderColor: tokens.primaryLow, bgcolor: tokens.aquaPale },
                        '&:focus-visible': { outline: `2px solid ${tokens.teal}`, outlineOffset: 2 },
                      }}
                    >
                      <AppIcon name="book" sx={{ '& svg': { width: 15, height: 15 } }} />
                      مراجع ({toFa(m.evidence.sources.length)})
                    </Box>
                  </Box>
                ) : null}
                {m.author === 'ai' && !m.streaming && i === lastAiIndex
                  && !m.image_reading && m.answer_meta?.grounding_status !== 'unsupported' ? (
                  <Box
                    className="ta-message-actions"
                    sx={{
                      alignSelf: 'flex-start',
                      display: 'flex',
                      flexWrap: 'wrap',
                      justifyContent: 'flex-start',
                      gap: '7px',
                      mt: '-5px',
                      maxWidth: '86%',
                    }}
                  >
                    {(m.next_actions ?? []).slice(0, 2).map((action) => (
                      <Box
                        key={`${m.id ?? i}-${action.type}`}
                        component="button"
                        type="button"
                        disabled={sending || offline}
                        onClick={() => void send(action.prompt)}
                        sx={{
                          px: '11px',
                          py: '7px',
                          border: `1px solid ${tokens.primaryLow}`,
                          borderRadius: '999px',
                          backgroundColor: tokens.surface,
                          color: tokens.teal,
                          fontSize: 11.5,
                          fontWeight: 700,
                          cursor: sending || offline ? 'not-allowed' : 'pointer',
                          opacity: sending || offline ? 0.55 : 1,
                        }}
                      >
                        {action.label}
                      </Box>
                    ))}
                    {m.id && (
                      <Box
                        component="button"
                        type="button"
                        className="ta-got-answer"
                        disabled={gotAnswerFor === m.id}
                        onClick={() => {
                          if (!m.id || gotAnswerFor === m.id) return
                          setGotAnswerFor(m.id)
                          trackEvent('got_answer', {
                            session_id: sessionId ?? undefined,
                            message_id: m.id,
                          })
                          toast.show('خوشحالم که کمکت کرد!')
                        }}
                        sx={{
                          px: '11px', py: '7px',
                          border: `1px solid ${tokens.primaryLow}`,
                          borderRadius: '999px',
                          backgroundColor: gotAnswerFor === m.id
                            ? tokens.aquaSoft : tokens.surface,
                          color: tokens.teal,
                          fontFamily: 'inherit',
                          fontSize: 11.5, fontWeight: 700,
                          cursor: gotAnswerFor === m.id ? 'default' : 'pointer',
                          opacity: gotAnswerFor === m.id ? 0.7 : 1,
                        }}
                      >
                        {gotAnswerFor === m.id ? 'جوابم رو گرفتم ✓' : 'جوابم رو گرفتم'}
                      </Box>
                    )}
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
                  </Box>
                ) : null}
                {m.author === 'ai' && m.suggested_roadmap && m.id ? (
                  <RoadmapSuggestionCard
                    sessionId={sessionId ?? ''}
                    messageId={m.id}
                    title={m.suggested_roadmap.title}
                    subject={m.suggested_roadmap.subject}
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
              </Fragment>
            ))}
          </>
        )}
      </Box>

      <TutorSourcesSheet
        open={sourcesOpen}
        sources={activeSources}
        onClose={closeSources}
      />

      <TutorHistorySheet
        open={historyOpen}
        mode={historyMode}
        subjects={shownSubjects}
        field={profileRes.data?.field}
        primary={primaryUser}
        activeSessionId={sessionId}
        reloadKey={historyKey}
        onClose={() => setHistoryOpen(false)}
        onModeChange={setHistoryMode}
        onPickSession={(s) => void openSession(s.id, s.subject)}
        onPickSubject={(subject) => void startChat(subject)}
        onDeleted={handleDeleted}
      />

      {/* Composer — only enabled once a subject/session is active. Quick
          actions, the divider, and the input row are one fixed block so they
          read as a single bar rather than the chips scrolling with the
          conversation. */}
      <Box
        component="form"
        ref={composerFormRef}
        className="ta-chat-composer"
        onSubmit={(e) => {
          e.preventDefault()
          if (pendingImage) void sendImage(draft)
          else send(draft)
        }}
        sx={{
          // Sized and centred like the app column itself — full page width up
          // to the shared 480px cap — so the bar tracks the shell instead of
          // sitting at a fixed measure of its own. Both insets plus an auto
          // inline margin centre it in any writing direction.
          position: 'fixed',
          insetInlineStart: 0,
          insetInlineEnd: 0,
          bottom: 0,
          width: FIXED_APP_SURFACE_WIDTH,
          marginInline: 'auto',
          backgroundColor: tokens.bg,
          pt: '12px',
          // The home indicator sits inside the bar's own padding, so the input
          // row never lands under it on a notched phone.
          pb: `calc(16px + ${BOTTOM_SAFE_AREA})`,
          // Same floating side spacing the shell's <main> uses, so the controls
          // line up with the message bubbles above them.
          px: APP_INLINE_GUTTER,
          display: 'flex',
          flexDirection: 'column',
          alignItems: 'center',
          gap: '12px',
          zIndex: 25,
          opacity: sessionId && !primaryBlocked ? 1 : 0.5,
          pointerEvents: sessionId && !primaryBlocked ? 'auto' : 'none',
          // Stretch every row to the padded measure; `alignItems: center` would
          // otherwise shrink them to their content width.
          '& > *': { width: '100%' },
        }}
      >
        {sessionId && quickActions.length > 0 && (
          <Box
            className="ta-quick-actions"
            sx={{ display: 'flex', flexWrap: 'nowrap', overflowX: 'auto', gap: '8px', scrollbarWidth: 'none', '&::-webkit-scrollbar': { display: 'none' } }}
          >
            {quickActions.map((qa) => (
              <Box
                key={qa.label}
                component="button"
                type="button"
                disabled={sending || offline}
                onClick={() => {
                  if (qa.insertOnly) {
                    updateDraft(qa.prompt)
                    return
                  }
                  send(qa.prompt)
                }}
                className="ta-quick-action"
                sx={{
                  flex: 'none',
                  px: '13px',
                  py: '9px',
                  border: 'none',
                  borderRadius: '9999px',
                  backgroundColor: tokens.neutral3,
                  color: tokens.muted,
                  fontSize: 11.5,
                  fontWeight: 700,
                  cursor: sending || offline ? 'not-allowed' : 'pointer',
                  opacity: sending || offline ? 0.55 : 1,
                  boxShadow: 'none',
                }}
              >
                {qa.label}
              </Box>
            ))}
          </Box>
        )}

        {sessionId && (pendingImage ? imagePrice : messagePrice) != null && (
          <Box
            className="ta-chat-cost"
            sx={{
              display: 'flex', alignItems: 'center', justifyContent: 'space-between',
              gap: '10px', px: '2px', fontSize: 11, color: tokens.muted,
            }}
          >
            <Typography component="span" sx={{ fontSize: 11, color: tokens.muted }}>
              هزینهٔ این {pendingImage ? 'عکس' : 'پیام'}:{' '}
              {toFa((pendingImage ? imagePrice : messagePrice) ?? 0)} بامبو
            </Typography>
            {bambooBalance != null && (
              <Typography
                component="span"
                sx={{
                  fontSize: 11,
                  color: bambooBalance < ((pendingImage ? imagePrice : messagePrice) ?? 0)
                    ? tokens.error : tokens.muted,
                }}
              >
                مانده: {toFa(bambooBalance)} بامبو
                {bambooBalance < ((pendingImage ? imagePrice : messagePrice) ?? 0)
                  ? ' · بامبوی کافی نداری' : ''}
              </Typography>
            )}
          </Box>
        )}

        <Box sx={{ height: '1px', flexShrink: 0, backgroundColor: tokens.primaryLow }} />

        <VoiceComposerBar voice={voice} />

        {pendingImage && (
          <Box sx={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
            <Box sx={{ position: 'relative', flex: 'none', lineHeight: 0 }}>
              <Box
                component="img"
                src={pendingImage.url}
                alt=""
                sx={{
                  width: 52, height: 52, borderRadius: '10px', objectFit: 'cover',
                  border: `1px solid ${tokens.border}`,
                }}
              />
              <Box
                component="button"
                type="button"
                aria-label="حذف عکس"
                onClick={() => setPendingImage(null)}
                sx={{
                  position: 'absolute', top: -6, insetInlineEnd: -6,
                  width: 20, height: 20, borderRadius: '50%', border: 'none', p: 0,
                  display: 'grid', placeItems: 'center', lineHeight: 1,
                  backgroundColor: tokens.surfaceInverse, color: tokens.onSurfaceInverse,
                  fontSize: 13, cursor: 'pointer',
                }}
              >
                ×
              </Box>
            </Box>
            <Typography sx={{ m: 0, fontSize: 11.5, color: tokens.muted }}>
              عکس آماده ارسال است
            </Typography>
          </Box>
        )}

        {/* Bottom-aligned, so the avatar, camera and send button stay level
            with the last line as the message box grows upward. */}
        <Box sx={{ display: 'grid', gridTemplateColumns: '40px 40px minmax(0, 1fr) 42px', gap: '8px', alignItems: 'end' }}>
          <Box
            component="img"
            src={composerAvatar.image}
            alt=""
            sx={{ width: 40, height: 40, borderRadius: '50%', objectFit: 'cover', border: `1px solid ${tokens.primaryLow}` }}
          />
          <input
            ref={fileInputRef}
            type="file"
            accept="image/*"
            hidden
            onChange={async (e) => {
              const file = e.target.files?.[0]
              e.target.value = '' // let the same file be picked twice
              if (!file) return
              setUploading(true)
              try {
                setPendingImage(await uploadTutorImage(file))
              } catch (err: unknown) {
                toast.show(errorMessage(err, 'آپلود عکس ناموفق بود.'))
              } finally {
                setUploading(false)
              }
            }}
          />
          <Box
            component="button"
            type="button"
            aria-label="افزودن عکس"
            onClick={() => fileInputRef.current?.click()}
            disabled={!sessionId || uploading || sending}
            sx={{
              width: 40,
              height: 40,
              border: `1px solid ${tokens.border}`,
              borderRadius: '10px',
              display: 'grid',
              placeItems: 'center',
              color: tokens.fg,
              backgroundColor: tokens.surface,
              boxShadow: 'none',
              cursor: !sessionId || uploading || sending ? 'not-allowed' : 'pointer',
              opacity: uploading ? 0.6 : 1,
            }}
          >
            <AppIcon name="camera" sx={{ '& svg': { width: 19, height: 19 } }} />
          </Box>
          <Box sx={{ position: 'relative', minWidth: 0, width: '100%' }}>
            <InputBase
              ref={draftBoxRef}
              multiline
              maxRows={COMPOSER_MAX_ROWS}
              inputProps={{ 'aria-label': 'پیام', enterKeyHint: 'enter' }}
              placeholder={
                offline
                  ? 'اتصال قطع است — متن ذخیره می‌شود'
                  : !sessionId
                    ? 'ابتدا یک درس انتخاب کنید'
                    : pendingImage
                      ? 'توضیح عکس (اختیاری)...'
                      : 'اینجا بنویس...'
              }
              autoComplete="off"
              value={draft}
              // Typing stays enabled while offline: the draft is saved, so the
              // student can keep writing and send once the connection returns.
              disabled={!sessionId || sending}
              onChange={(e) => updateDraft(e.target.value)}
              onKeyDown={(e) => {
                // On a phone Enter is a new line and the send button sends; with
                // a keyboard Enter sends and Shift+Enter breaks the line. Never
                // mid-composition (an IME's Enter only confirms the word).
                if (e.key !== 'Enter' || e.shiftKey || e.nativeEvent.isComposing || isTouchKeyboard()) return
                e.preventDefault()
                composerFormRef.current?.requestSubmit()
              }}
              sx={{
                width: '100%',
                minWidth: 0,
                minHeight: COMPOSER_ROW_HEIGHT,
                boxSizing: 'border-box',
                border: `1px solid ${tokens.border}`,
                borderRadius: '10px',
                px: '17px',
                ...(pendingImage && voice.supported ? { paddingInlineEnd: '46px' } : null),
                py: '8px',
                color: tokens.fg,
                backgroundColor: tokens.surface,
                fontFamily: 'inherit',
                fontSize: 14,
                lineHeight: '24px',
                '& textarea': { p: 0, lineHeight: '24px' },
                // Past the last allowed row the box stops growing and scrolls.
                '& textarea::-webkit-scrollbar': { width: 0 },
              }}
            />
            {pendingImage && voice.supported && (
              <Box sx={{ position: 'absolute', insetInlineEnd: 6, bottom: 5, lineHeight: 0 }}>
                <VoiceMicButton voice={voice} size={32} disabled={!sessionId || sending} />
              </Box>
            )}
          </Box>
          {!draft.trim() && !pendingImage && voice.supported ? (
            <VoiceMicButton voice={voice} disabled={!sessionId || sending} />
          ) : (
            <Box
              component="button"
              type="submit"
              aria-label="ارسال"
              disabled={!sessionId || sending || offline || (!pendingImage && !draft.trim())}
              sx={{
                width: 42,
                height: 42,
                border: 0,
                borderRadius: '10px',
                display: 'grid',
                placeItems: 'center',
                color: tokens.accentOn,
                backgroundColor: tokens.teal,
                cursor: sessionId && !sending && !offline ? 'pointer' : 'not-allowed',
                boxShadow: 'none',
                opacity: sending || offline ? 0.7 : 1,
                '&:focus-visible': { outline: `2px solid ${tokens.teal}`, outlineOffset: 2 },
              }}
            >
              <AppIcon name="send" sx={{ '& svg': { width: 21, height: 21 } }} />
            </Box>
          )}
        </Box>
      </Box>
    </Box>
  )
}
