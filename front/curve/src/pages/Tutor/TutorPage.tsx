import { useCallback, useEffect, useRef, useState } from 'react'
import { Alert, Box, Typography } from '@mui/material'
import { useNavigate } from 'react-router-dom'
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
import { createTypewriter } from './typewriter'
import { prepareTutorAnswer } from '../../shared/markdown/tutorReadability'
import { RoadmapSuggestionCard } from './components/RoadmapSuggestionCard'
import { BambooChip } from '../../shared/components/BambooChip'
import { refreshBambooBalance } from '../../shared/hooks/useBambooBalance'
import { submitAnswerFeedback, trackEvent } from '../../shared/api/analyticsApi'
import { QuizCard } from './components/QuizCard'
import { TutorSourcesSheet } from './components/TutorSourcesSheet'
import { ImageReadingCard } from './ImageReadingCard'
import { useVoiceInput } from '../../shared/voice/useVoiceInput'
import type { RecordedAudio } from '../../shared/voice/audioRecorder'
import { routeTranscript } from '../../shared/voice/transcript'
import { VoiceMessageBubble } from './components/VoiceMessageBubble'
import {
  fetchSubjects,
  listSessions,
  createSession,
  fetchSessionMessages,
  streamSessionMessage,
  sendMessage,
  tutorMediaUrl,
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
  const activeSession = useRef(sessionId)
  useEffect(() => { activeSession.current = sessionId }, [sessionId])
  const attachment = useTutorImage(sessionId)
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
  const { pageRef, areaRef, threadRef, onScroll, jumpToLatest, showLatest } =
    useTutorViewport(sessionId, loadingSession, sending)
  const connection = useOnlineStatus()
  const offline = connection !== 'online'
  const profileRes = useAsync(getProfile)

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
  }, [user?.id, user?.grade, revokeAllBlobUrls, loadCapabilities, loadSubjects, setPendingImage])

  const voice = useVoiceInput({
    enabled: !!sessionId && !sending && !attachment.preview && !primaryBlocked && !loadingSession,
    offline,
    onCaptured: (capture) => void sendVoice(capture),
    toast: (message) => toast.show(message),
  })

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
          refreshBambooBalance()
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
      const result = await sendMessage(sessionId, clean, image.attachment_id)
      refreshBambooBalance()
      // A successful POST already contains the reading. A second request
      // could fail and wrongly offer to resend a paid message.
      const sentAt = new Date().toISOString()
      setMessages((prev) => prev.map((m) => {
        if (m === userMsg) return { ...result.user, attachment_url: result.user.attachment_url ?? image.url, sentAt: userMsg.sentAt }
        if (m.session_id === streamId) return { ...result.ai, sentAt }
        return m
      }))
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
      // Never restore a failed upload into another conversation.
      if (activeSession.current !== sessionId) {
        saveChatDraft(sessionId, clean)
        return
      }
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
  const newChat = () => { setHistoryMode('new'); setHistoryOpen(true) }
  const firstDate = messages[0]?.sentAt ? todayFa(new Date(messages[0].sentAt)) : null

  // A user message carries no `image_reading` of its own — only the AI card
  // that follows it does. Detect "this user message had an image" from that
  // neighbour so the 30-day-expired placeholder can render without a request.
  function wasImageMessage(index: number): boolean {
    return Boolean(messages[index + 1]?.image_reading)
  }

  return (
    <Box ref={pageRef} className={styles.page} sx={{ mt: '-20px', mx: `calc(-1 * ${APP_INLINE_GUTTER})` }}>
      <header className={styles.header}>
        <button type="button" className={styles.icon} aria-label="بازگشت" onClick={() => nav(-1)}>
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
            <button type="button" className={styles.subject} onClick={newChat}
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
      <div className={styles.conversation}>
        <div ref={areaRef} className={styles.area} role="log" aria-label="پیام‌های گفتگو" onScroll={onScroll}>
          <div className={styles.thread} ref={threadRef}>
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
                  انتخاب درس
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
                    key={m.id ?? m.localId ?? i}
                    className={m.author === 'ai' ? styles.answer : styles.question}
                    aria-label={m.author === 'ai' ? 'پاندرابات' : 'شما'}
                    title={m.sentAt ? timeFa(m.sentAt) : undefined}
                  >
                    {m.author === 'ai' && <img src={pandaAvatar} alt="" />}
                    <div className={m.author === 'ai' ? styles.answerBody : undefined}>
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
                              url={m.voice_url ? tutorMediaUrl(m.voice_url) : null}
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
                              <p>{m.text}</p>
                            )
                          )}
                        </>
                      )}
                      {m.author === 'ai' && m.quiz?.options?.length ? (
                        <Box sx={{ mt: '10px' }}>
                          <QuizCard
                            quiz={m.quiz}
                            live={i === liveQuizIndex}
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
                      {m.author === 'ai' && !m.streaming && i === messages.length - 1
                        && !m.image_reading && m.answer_meta?.grounding_status !== 'unsupported' && (
                        <>
                          <div className={styles.tools}>
                            <button type="button" className={styles.hintToggle}
                              aria-expanded={hintsOpen} aria-controls="tutor-hints"
                              onClick={() => setHintsOpen(!hintsOpen)}>
                              <Lightbulb size={17} strokeWidth={1.9} />
                              پیشنهادها
                              {hintsOpen ? <ChevronUp size={15} /> : <ChevronDown size={15} />}
                            </button>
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
                          <div id="tutor-hints" hidden={!hintsOpen}>
                            <div className={styles.choices}>
                              {followUps.map((action) => (
                                <button key={action.prompt} type="button" className={styles.hint}
                                  disabled={actionsDisabled} onClick={() => void send(action.prompt)}>
                                  <CornerDownLeft size={16} />
                                  {action.label}
                                </button>
                              ))}
                            </div>
                          </div>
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

      {sessionId && (
        <TutorComposer
          draft={draft}
          draftRef={draftRef}
          onChange={updateDraft}
          onSend={() => { void (pendingImage ? sendImage(draft) : send(draft)) }}
          disabled={sending || primaryBlocked || loadingSession}
          offline={offline}
          image={attachment}
          voice={voice}
        />
      )}
    </Box>
  )
}
