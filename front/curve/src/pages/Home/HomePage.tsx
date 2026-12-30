import { useEffect, useEffectEvent, useRef, useState, type ChangeEvent } from 'react'
import { useLocation, useNavigate, useViewTransitionState } from 'react-router-dom'
import {
  Bell,
  BookOpen,
  Camera,
  ChevronLeft,
  ClipboardCheck,
  Flame,
  GraduationCap,
  History,
  Images,
  Menu,
  Mic,
  Paperclip,
  Send,
  Sparkles,
  Timer,
  X,
} from 'lucide-react'
import { APP_MAX_WIDTH, BOTTOM_NAV_HEIGHT, BOTTOM_SAFE_AREA } from '../../theme/layout'
import panda from '../../assets/mascot/panda-chat-header.webp'
import { useAuth } from '../../shared/hooks/useAuth'
import { useBottomNavHidden } from '../../shared/hooks/useBottomNavHidden'
import { APP_BLOCKER_URL, useSupportsNativeBlocker } from '../../shared/hooks/useInAppHost'
import { useDocumentTitle } from '../../shared/hooks/useDocumentTitle'
import { BottomNav } from '../../shared/components/BottomNav'
import { BambooChip } from '../../shared/components/BambooChip'
import { useToast } from '../../shared/components/Toast'
import { useEntry, type EntryIntent } from '../../shared/entry/entryContext'
import { AuthSheet } from '../../shared/entry/AuthSheet'
import { trackEntry } from '../../shared/entry/visit'
import { isPrimaryUser } from '../../shared/primary'
import { listSessions, type ChatSession } from '../../shared/api/tutorApi'
import { TutorHistorySheet } from '../Tutor/components/TutorHistorySheet'
import { VoiceComposerBar, VoiceMicButton } from '../Tutor/components/VoiceComposerBar'
import { usePreview } from '../Tutor/usePreview'
import { useTurnVoice } from '../Tutor/useTurnVoice'
import { toHistoryRow } from '../Tutor/historyMappers'
import { FreeCreditNotice } from './components/FreeCreditNotice'
import { NotificationPermissionSheet } from './components/NotificationPermissionSheet'
import { destination, latestChat } from './homeActions'
import s from './Home.module.css'

const actions = [
  { icon: BookOpen, label: 'یه مبحث رو بهم یاد بده', path: '/app/learn/new' },
  { icon: ClipboardCheck, label: 'ازم امتحان بگیر', path: '/app/exams' },
  import.meta.env.VITE_FINAL_EXAM_ENABLED === 'true'
    ? { icon: GraduationCap, label: 'سؤال‌های امتحان نهایی رو ببینم', path: '/app/final-exams' }
    : { icon: Flame, label: 'چالش امروز رو شروع کنم', path: '/app/daily-challenge' },
  { icon: Timer, label: 'می‌خوام با تمرکز درس بخونم', path: '/app/focus' },
]

function Resume({ open, reload }: { open: (id: string) => void; reload: number }) {
  const [session, setSession] = useState<ChatSession | null>(null)
  useEffect(() => {
    let ignore = false
    listSessions()
      .then((data) => {
        if (!ignore) setSession(latestChat(data.sessions))
      })
      .catch(() => {})
    return () => {
      ignore = true
    }
  }, [reload])
  if (!session) return null
  const row = toHistoryRow(session)
  return (
    <button className={s.resume} onClick={() => open(row.id)}>
      <History size={22} />
      <span>
        {row.title}
        <small>{[row.subject, row.when].filter(Boolean).join(' · ')}</small>
      </span>
      ادامه <ChevronLeft size={17} />
    </button>
  )
}

export function HomePage() {
  useDocumentTitle('پاندرابات')
  const nav = useNavigate()
  const transitioningToChat = useViewTransitionState('/app/tutor')
  const location = useLocation()
  const hidden = useBottomNavHidden()
  const nativeFocus = useSupportsNativeBlocker()
  const toast = useToast()
  const { user, hydrating } = useAuth()
  const { ready, draft, edit, intent, request, take, firstTurn: turn, setHandoff } = useEntry()
  const member = ready ? user : null
  const primary = isPrimaryUser(member)
  const preview = usePreview(draft.file)
  const [history, setHistory] = useState(false)
  const [reload, setReload] = useState(0)
  const [keyboard, setKeyboard] = useState(false)
  const page = useRef<HTMLDivElement>(null)
  const camera = useRef<HTMLInputElement>(null)
  const gallery = useRef<HTMLInputElement>(null)
  const started = useRef(false)
  const entered = useRef(false)
  function open(id: string) {
    nav('/app/tutor?session=' + encodeURIComponent(id), { viewTransition: true })
  }
  function startChat(text: string, id?: string, voice_id?: string) {
    if (turn.busy || turn.unresolved || turn.waiting) return
    setHandoff(undefined)
    void turn.send({ id, text, file: draft.file, voice_id })
    nav('/app/tutor', { viewTransition: true })
  }
  const { voice, converting } = useTurnVoice({
    scope: member?.id,
    enabled: ready && !turn.busy && !turn.unresolved,
    offline: !navigator.onLine,
    hasImage: !!draft.file,
    onDraft: (text) => edit({ ...draft, text }),
    onSend: (text, voice_id) => startChat(text, undefined, voice_id),
  })
  const busy = turn.busy || converting || !!turn.unresolved || !!turn.waiting
  const recording = voice.phase !== 'idle'
  const hasDraft = Boolean(draft.text.trim() || draft.file)

  function perform(action: EntryIntent) {
    if (action.kind === 'send') {
      if (hasDraft) startChat(draft.text.trim(), action.id)
    } else if (action.kind === 'navigate') {
      const path = action.path
      if (path === 'history') setHistory(true)
      else if (path === '/app/focus' && nativeFocus) window.location.assign(APP_BLOCKER_URL)
      else if (primary && /^\/app\/(final-exams|daily-challenge)/.test(path))
        toast.show('این بخش هنوز برای پایه‌ات آماده نیست.')
      else if (destination(path)) nav(path)
    } else if (action.kind === 'record')
      toast.show(
        voice.supported ? 'برای ضبط، دکمهٔ میکروفون رو نگه دار.' : 'ضبط صدا توی این مرورگر پشتیبانی نمی‌شه.',
      )
  }

  function gate(action: EntryIntent, deep = false) {
    if (hydrating || busy) return
    const entry = deep ? 'deeplink' : action.kind === 'navigate' ? 'feature' : action.kind
    if (ready) return perform(action)
    trackEntry(
      'action_requested',
      entry,
      action.kind === 'send' ? (draft.file ? 'photo' : 'text') : undefined,
    )
    trackEntry('auth_opened', entry)
    request(action)
  }
  function go(path: string) {
    gate({ kind: 'navigate', path })
  }
  const openInitial = useEffectEvent(() => {
    if (hydrating || entered.current) return
    entered.current = true
    const path = destination(location.state?.from)
    trackEntry('home_viewed', path ? 'deeplink' : 'signin')
    if (path || location.state?.login) {
      nav('/app/home', { replace: true, state: null })
      if (path) gate({ kind: 'navigate', path }, true)
      else if (!ready) gate({ kind: 'signin' })
    }
  })
  useEffect(() => {
    openInitial()
  }, [hydrating, location.state])
  const resume = useEffectEvent(() => {
    if (intent && ready) {
      const action = take()
      if (action) perform(action)
    }
  })
  useEffect(() => {
    resume()
  }, [intent, ready])
  const previous = useRef(member?.id)
  useEffect(() => {
    if (previous.current && !member) {
      setHistory(false)
      request({ kind: 'signin' })
    }
    previous.current = member?.id
  }, [member, request])

  useEffect(() => {
    const vp = window.visualViewport
    if (!vp) return
    function resize() {
      if (!vp || vp.scale !== 1) return
      const small = vp.height < window.innerHeight - 100
      setKeyboard(small)
      if (page.current) {
        page.current.style.height = small ? vp.height + 'px' : '100dvh'
        page.current.style.top = small ? vp.offsetTop + 'px' : '0'
      }
    }
    resize()
    vp.addEventListener('resize', resize)
    vp.addEventListener('scroll', resize)
    return () => {
      vp.removeEventListener('resize', resize)
      vp.removeEventListener('scroll', resize)
    }
  }, [])

  function choose(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0]
    event.target.value = ''
    if (!file || busy) return
    if (!file.type.startsWith('image/')) return toast.show('لطفاً یک عکس انتخاب کن.')
    if (!ready) trackEntry('photo_selected', 'send', 'photo')
    edit({ ...draft, file })
  }
  const showNav = !hidden && !keyboard
  return (
    <div
      className={s.home}
      data-chat-transition={transitioningToChat && showNav ? '' : undefined}
      ref={page}
      style={{
        maxWidth: APP_MAX_WIDTH,
        paddingBottom: 'calc(' + (showNav ? BOTTOM_NAV_HEIGHT : 0) + 'px + ' + BOTTOM_SAFE_AREA + ')',
      }}
    >
      <header className={s.header}>
        <button className={s.icon} aria-label="گفتگوهای من" onClick={() => go('history')}>
          <Menu size={25} />
        </button>
        <strong>
          پاندرابات
          {member?.display_name && <small className={s.mobileGreeting}>سلام {member.display_name}!</small>}
        </strong>
        {member ? (
          <>
            <button className={s.icon} aria-label="اعلان‌ها" onClick={() => go('/notifications')}>
              <Bell size={21} />
            </button>
            <BambooChip tone="light" />
          </>
        ) : (
          <button disabled={hydrating} className={s.login} onClick={() => gate({ kind: 'signin' })}>
            ورود و ثبت‌نام
          </button>
        )}
      </header>
      <main className={s.scroll}>
        <section className={s.hero}>
          <div className={s.art}>
            <img src={panda} alt="" />
            <Sparkles size={20} />
            <span>+</span>
            <span>÷</span>
            <span>×</span>
          </div>
          {member?.display_name && <div className={s.greeting}>سلام {member.display_name}!</div>}
          <h1>کجای درست گیر کردی؟</h1>
          <p>از روی کتاب خودت، قدم‌به‌قدم با هم حلش می‌کنیم.</p>
          <button className={s.camera} disabled={busy || recording} onClick={() => camera.current?.click()}>
            <Camera size={24} />
            از سؤالت عکس بگیر
          </button>
          <button className={s.gallery} disabled={busy || recording} onClick={() => gallery.current?.click()}>
            <Images size={18} />
            انتخاب از گالری
          </button>
        </section>
        {member && (
          <>
            <Resume key={member.id} open={open} reload={reload} />
            {!intent && !turn.busy && !hasDraft && <FreeCreditNotice />}
          </>
        )}
        <section className={s.list}>
          <h2>دیگه چه کمکی می‌تونم بکنم؟</h2>
          {actions.map(({ label, path, icon: Icon }, i) =>
            primary && (path === '/app/final-exams' || path === '/app/daily-challenge') ? null : (
              <button key={path} disabled={busy} onClick={() => go(path)}>
                <span data-color={i}>
                  <Icon size={21} />
                </span>
                {label}
                <ChevronLeft size={19} />
              </button>
            ),
          )}
        </section>
      </main>
      <input
        hidden
        ref={camera}
        aria-label="دوربین"
        type="file"
        capture="environment"
        accept="image/*"
        onChange={choose}
      />
      <input hidden ref={gallery} aria-label="گالری" type="file" accept="image/*" onChange={choose} />
      <form
        className={s.composer}
        onSubmit={(e) => {
          e.preventDefault()
          if (hasDraft) gate({ kind: 'send', id: crypto.randomUUID() })
        }}
      >
        {preview && (
          <div className={s.attachment}>
            <img src={preview} alt="عکس انتخاب‌شده" />
            <button
              type="button"
              className={s.icon}
              disabled={busy}
              onClick={() => edit({ text: draft.text })}
              aria-label="حذف عکس"
            >
              <X size={18} />
            </button>
          </div>
        )}
        {(turn.busy || turn.waiting || turn.unresolved) && (
          <button type="button" className={s.gallery} onClick={() => {
            nav('/app/tutor')
            if (turn.unresolved) void turn.check()
          }}>
            {turn.unresolved ? 'بررسی وضعیت پیام قبلی' : 'ادامهٔ گفتگو'}
          </button>
        )}
        {converting && (
          <div className={s.status} role="status">
            دارم به صدات گوش می‌دم…
          </div>
        )}
        <VoiceComposerBar voice={voice} />
        {!recording && (
          <div className={s.line}>
            <div className={s.input}>
              <button
                type="button"
                className={s.icon}
                disabled={busy}
                onClick={() => camera.current?.click()}
                aria-label="عکس بگیر"
              >
                <Camera size={21} />
              </button>
              <button
                type="button"
                className={s.icon}
                disabled={busy}
                onClick={() => gallery.current?.click()}
                aria-label="پیوست عکس"
              >
                <Paperclip size={20} />
              </button>
              <textarea
                id="home-question"
                rows={1}
                placeholder="سؤالت رو بنویس…"
                aria-label="سؤال"
                value={draft.text}
                disabled={busy}
                onChange={(e) => {
                  if (!ready && !started.current && e.target.value) {
                    started.current = true
                    trackEntry('draft_started', 'send', 'text')
                  }
                  edit({ ...draft, text: e.target.value })
                }}
                onKeyDown={(e) => {
                  if (
                    e.key === 'Enter' &&
                    !e.shiftKey &&
                    !e.nativeEvent.isComposing &&
                    !matchMedia('(pointer:coarse)').matches
                  ) {
                    e.preventDefault()
                    e.currentTarget.form?.requestSubmit()
                  }
                }}
              />
            </div>
            {hasDraft || (ready && !voice.supported) ? (
              <button className={s.send} type="submit" disabled={!hasDraft || busy || hydrating} aria-label="ارسال">
                <Send size={21} />
              </button>
            ) : !ready ? (
              <button
                type="button"
                className={s.send}
                aria-label="ورودی صوتی"
                onClick={() => gate({ kind: 'record' })}
              >
                <Mic size={24} />
              </button>
            ) : (
              <VoiceMicButton voice={voice} disabled={busy} />
            )}
          </div>
        )}
      </form>
      {showNav && <BottomNav active="chat" onRequest={ready && !busy ? undefined : go} />}
      {intent && !ready && !hydrating && <AuthSheet preview={preview} />}
      {member && (
        <>
          <NotificationPermissionSheet ready={!busy && !intent && !history && !hasDraft} />
          <TutorHistorySheet
            open={history}
            mode="list"
            subjects={[]}
            activeSessionId={null}
            reloadKey={reload}
            onClose={() => setHistory(false)}
            onModeChange={() => setHistory(false)}
            onPickSession={(item) => open(item.id)}
            onPickSubject={() => {}}
            onDeleted={() => setReload((n) => n + 1)}
          />
        </>
      )}
    </div>
  )
}
