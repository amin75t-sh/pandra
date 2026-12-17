import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { BASE_VOICE_KEYS, EN_VOICE_KEY, getAsrAssets } from './asrAssets'
import { createAsrClient, type AsrClient } from './asrClient'
import { startRecording, type RecordingSession } from './audioRecorder'
import { supportsVoiceInput } from './capabilities'
import { routeTranscript } from './transcript'
import {
  classifyDrag,
  initialVoiceState,
  isShortTap,
  voiceReducer,
  type DragResult,
  type VoiceEvent,
  type VoicePhase,
  type VoiceState,
} from './voiceState'

export interface VoiceInputOptions {
  /** False while there is no session or a message is already sending. */
  enabled: boolean
  offline: boolean
  hasImage: boolean
  send: (text: string) => void | Promise<void>
  sendImage: (text: string) => void | Promise<void>
  updateDraft: (text: string) => void
  toast: (message: string) => void
}

export interface VoiceInputController {
  supported: boolean
  phase: VoicePhase
  elapsedMs: number
  amplitude: number
  progress: number
  transcribingLabel: string | null
  drag: DragResult
  pressStart: (clientX: number, clientY: number) => void
  dragTo: (clientX: number, clientY: number) => void
  pressEnd: () => void
  lockedSend: () => void
  lockedCancel: () => void
  cancelDownload: () => void
}

const IDLE_DRAG: DragResult = {
  offsetX: 0,
  offsetY: 0,
  cancelArmed: false,
  lockArmed: false,
}

/** Release the WASM heap after this long without voice input. */
const IDLE_TERMINATE_MS = 3 * 60_000

export function useVoiceInput(options: VoiceInputOptions): VoiceInputController {
  const optionsRef = useRef(options)
  optionsRef.current = options

  const supported = useMemo(() => supportsVoiceInput(), [])

  const stateRef = useRef<VoiceState>(initialVoiceState)
  const [state, setState] = useState<VoiceState>(initialVoiceState)
  const dispatch = useCallback((event: VoiceEvent): VoiceState => {
    const next = voiceReducer(stateRef.current, event)
    stateRef.current = next
    setState(next)
    return next
  }, [])

  const [elapsedMs, setElapsedMs] = useState(0)
  const [amplitude, setAmplitude] = useState(0)
  const [progress, setProgress] = useState(0)
  const [transcribingLabel, setTranscribingLabel] = useState<string | null>(null)
  const [drag, setDrag] = useState<DragResult>(IDLE_DRAG)

  const mountedRef = useRef(true)
  const pointerHeldRef = useRef(false)
  const checkingReadyRef = useRef(false)
  const pressTokenRef = useRef(0)
  const startTimeRef = useRef(0)
  const originRef = useRef({ x: 0, y: 0 })
  const recorderRef = useRef<RecordingSession | null>(null)
  const recorderPromiseRef = useRef<Promise<RecordingSession> | null>(null)
  const tickRef = useRef<number | null>(null)
  const downloadAbortRef = useRef<AbortController | null>(null)
  const clientRef = useRef<AsrClient | null>(null)
  const idleTimerRef = useRef<number | null>(null)

  function stopTicker() {
    if (tickRef.current !== null) {
      window.clearInterval(tickRef.current)
      tickRef.current = null
    }
  }

  function clearIdleTimer() {
    if (idleTimerRef.current !== null) {
      window.clearTimeout(idleTimerRef.current)
      idleTimerRef.current = null
    }
  }

  function scheduleIdleTerminate() {
    clearIdleTimer()
    idleTimerRef.current = window.setTimeout(() => {
      idleTimerRef.current = null
      clientRef.current?.dispose()
      clientRef.current = null
    }, IDLE_TERMINATE_MS)
  }

  function cancelRecorder() {
    const rec = recorderRef.current
    recorderRef.current = null
    recorderPromiseRef.current = null
    rec?.cancel()
  }

  function resetTransientUi() {
    setElapsedMs(0)
    setAmplitude(0)
    setDrag(IDLE_DRAG)
  }

  function ensureAsrClient(): AsrClient {
    if (clientRef.current) return clientRef.current
    const assets = getAsrAssets()
    const client = createAsrClient({
      loadBase: async () => {
        const buffers = await assets.ensure([...BASE_VOICE_KEYS])
        return {
          wasm: buffers.get('wasm')!,
          vad: buffers.get('vad')!,
          tinylid: buffers.get('tinylid')!,
          fa: buffers.get('fa')!,
        }
      },
      loadLang: async (lang) => {
        if (lang === 'en') {
          setTranscribingLabel('در حال آماده‌سازی زبان انگلیسی…')
          const buffers = await assets.ensure([EN_VOICE_KEY], {
            onProgress: (p) => {
              if (mountedRef.current) {
                setTranscribingLabel(`در حال آماده‌سازی زبان انگلیسی… ${p.overall}٪`)
              }
            },
          })
          if (mountedRef.current) setTranscribingLabel('در حال تبدیل صدا…')
          return buffers.get(EN_VOICE_KEY)!
        }
        const buffers = await assets.ensure(['fa'])
        return buffers.get('fa')!
      },
    })
    clientRef.current = client
    return client
  }

  async function finishTranscribe() {
    setTranscribingLabel('در حال تبدیل صدا…')
    try {
      let rec = recorderRef.current
      if (!rec && recorderPromiseRef.current) {
        rec = await recorderPromiseRef.current
      }
      recorderRef.current = null
      recorderPromiseRef.current = null
      if (!rec) throw new Error('recorder unavailable')
      const pcm = await rec.stop()
      if (stateRef.current.phase !== 'transcribing') return
      if (pcm.length < 400) {
        optionsRef.current.toast('صدایی تشخیص داده نشد.')
        return
      }
      const client = ensureAsrClient()
      const result = await client.transcribe(pcm)
      const opts = optionsRef.current
      const route = routeTranscript({
        text: result.text,
        online: !opts.offline,
        hasImage: opts.hasImage,
      })
      if (route.kind === 'empty') {
        opts.toast('صدایی تشخیص داده نشد.')
      } else if (route.kind === 'draft') {
        opts.updateDraft(route.text)
        opts.toast('متن ذخیره شد؛ با وصل شدن اینترنت ارسال کنید.')
      } else if (route.kind === 'send-image') {
        void opts.sendImage(route.text)
      } else {
        void opts.send(route.text)
      }
      scheduleIdleTerminate()
    } catch (err) {
      if ((err as Error)?.name !== 'AbortError') {
        optionsRef.current.toast('تبدیل صدا ناموفق بود.')
      }
    } finally {
      setTranscribingLabel(null)
      resetTransientUi()
      dispatch({ type: 'transcribe-done' })
    }
  }

  async function beginRecording() {
    const token = ++pressTokenRef.current
    setElapsedMs(0)
    setAmplitude(0)
    setDrag(IDLE_DRAG)
    startTimeRef.current = performance.now()
    const next = dispatch({ type: 'press' })
    if (next.phase !== 'recording') return

    // Ticker: live timer + the 60 s cap.
    stopTicker()
    tickRef.current = window.setInterval(() => {
      const elapsed = performance.now() - startTimeRef.current
      setElapsedMs(elapsed)
      const ticked = voiceReducer(stateRef.current, { type: 'tick', elapsedMs: elapsed })
      if (ticked.phase !== stateRef.current.phase) {
        stateRef.current = ticked
        setState(ticked)
        if (ticked.phase === 'transcribing') {
          stopTicker()
          void finishTranscribe()
        }
      }
    }, 100)

    const promise = startRecording({
      onLevel: (value) => {
        if (mountedRef.current) setAmplitude(value)
      },
    })
    recorderPromiseRef.current = promise
    try {
      const rec = await promise
      if (pressTokenRef.current !== token || stateRef.current.phase !== 'recording' && stateRef.current.phase !== 'locked') {
        rec.cancel()
        return
      }
      recorderRef.current = rec
    } catch (err) {
      if (pressTokenRef.current !== token) return
      pressTokenRef.current++
      stopTicker()
      recorderPromiseRef.current = null
      recorderRef.current = null
      resetTransientUi()
      dispatch({ type: 'cancel' })
      const name = (err as Error)?.name
      optionsRef.current.toast(
        name === 'NotAllowedError'
          ? 'اجازه دسترسی به میکروفون داده نشد.'
          : 'دسترسی به میکروفون ممکن نشد.',
      )
    }
  }

  function pressStart(clientX: number, clientY: number) {
    if (!supported) return
    if (!optionsRef.current.enabled) return
    if (stateRef.current.phase !== 'idle') return
    if (checkingReadyRef.current) return
    originRef.current = { x: clientX, y: clientY }
    pointerHeldRef.current = true
    checkingReadyRef.current = true
    clearIdleTimer()
    void (async () => {
      let ready = false
      try {
        ready = await getAsrAssets().isReady(BASE_VOICE_KEYS)
      } finally {
        checkingReadyRef.current = false
      }
      if (!mountedRef.current || stateRef.current.phase !== 'idle') return
      if (ready) {
        if (!pointerHeldRef.current) {
          optionsRef.current.toast('برای ضبط صدا، دکمه را نگه دارید.')
          return
        }
        await beginRecording()
        return
      }
      const opts = optionsRef.current
      if (opts.offline) {
        opts.toast('برای اولین استفاده از تایپ صوتی به اینترنت نیاز است.')
        return
      }
      const abort = new AbortController()
      downloadAbortRef.current = abort
      setProgress(0)
      const downloading = dispatch({ type: 'download-start' })
      if (downloading.phase !== 'downloading') return
      try {
        await getAsrAssets().ensure([...BASE_VOICE_KEYS], {
          signal: abort.signal,
          onProgress: (p) => {
            if (mountedRef.current) setProgress(p.overall)
          },
        })
        if (abort.signal.aborted) return
        setProgress(100)
        dispatch({ type: 'download-done' })
        opts.toast('تایپ صوتی آماده است؛ دوباره نگه دارید.')
      } catch (err) {
        dispatch({ type: 'download-error' })
        if ((err as Error)?.name !== 'AbortError') {
          opts.toast('آماده‌سازی تایپ صوتی ناموفق بود.')
        }
      } finally {
        if (downloadAbortRef.current === abort) downloadAbortRef.current = null
      }
    })()
  }

  function dragTo(clientX: number, clientY: number) {
    if (stateRef.current.phase !== 'recording') return
    const dx = clientX - originRef.current.x
    const dy = clientY - originRef.current.y
    const result = classifyDrag(dx, dy)
    if (result.cancelArmed) {
      pressTokenRef.current++
      stopTicker()
      resetTransientUi()
      dispatch({ type: 'cancel' })
      cancelRecorder()
      return
    }
    if (result.lockArmed) {
      const next = dispatch({ type: 'drag', dx, dy })
      if (next.phase === 'locked') setDrag({ ...IDLE_DRAG, lockArmed: true })
      return
    }
    setDrag(result)
  }

  function pressEnd() {
    pointerHeldRef.current = false
    const phase = stateRef.current.phase
    if (phase === 'downloading' || phase === 'transcribing' || phase === 'idle') return
    if (phase === 'locked') {
      setDrag(IDLE_DRAG)
      return
    }
    if (phase !== 'recording') return
    stopTicker()
    const elapsed = performance.now() - startTimeRef.current
    setElapsedMs(elapsed)
    setAmplitude(0)
    setDrag(IDLE_DRAG)
    const next = dispatch({ type: 'release', elapsedMs: elapsed })
    if (next.phase === 'transcribing') {
      void finishTranscribe()
    } else {
      pressTokenRef.current++
      cancelRecorder()
      if (isShortTap(elapsed)) {
        optionsRef.current.toast('برای ضبط صدا، دکمه را نگه دارید.')
      }
    }
  }

  function lockedSend() {
    if (stateRef.current.phase !== 'locked') return
    stopTicker()
    const elapsed = performance.now() - startTimeRef.current
    setElapsedMs(elapsed)
    setDrag(IDLE_DRAG)
    const next = dispatch({ type: 'send' })
    if (next.phase === 'transcribing') void finishTranscribe()
  }

  function lockedCancel() {
    if (stateRef.current.phase !== 'locked') return
    pressTokenRef.current++
    stopTicker()
    resetTransientUi()
    dispatch({ type: 'cancel' })
    cancelRecorder()
  }

  function cancelDownload() {
    downloadAbortRef.current?.abort()
  }

  const disposeOnUnmount = useCallback(() => {
    mountedRef.current = false
    pointerHeldRef.current = false
    pressTokenRef.current++
    stopTicker()
    clearIdleTimer()
    downloadAbortRef.current?.abort()
    downloadAbortRef.current = null
    cancelRecorder()
    clientRef.current?.dispose()
    clientRef.current = null
  }, [])

  useEffect(() => {
    mountedRef.current = true
    if (supported) {
      // Warm manifest.json (~300 B) so the first mic press starts instantly.
      void getAsrAssets()
        .manifest()
        .catch(() => {})
    }
    return disposeOnUnmount
  }, [supported, disposeOnUnmount])

  return {
    supported,
    phase: state.phase,
    elapsedMs,
    amplitude,
    progress,
    transcribingLabel,
    drag,
    pressStart,
    dragTo,
    pressEnd,
    lockedSend,
    lockedCancel,
    cancelDownload,
  }
}
