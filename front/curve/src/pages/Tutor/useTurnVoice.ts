import { useEffect, useRef, useState } from 'react'
import { useVoiceInput } from '../../shared/voice/useVoiceInput'
import { routeTranscript } from '../../shared/voice/transcript'
import { uploadTutorVoice } from '../../shared/api/tutorApi'
import { useToast } from '../../shared/components/Toast'
import { trackEvent } from '../../shared/api/analyticsApi'
import { ApiError, errorMessage } from '../../shared/api/client'

interface Options {
  scope?: string
  enabled: boolean
  offline: boolean
  hasImage: boolean
  onDraft: (value: string) => void
  onSend: (text: string, voice_id?: string) => void
}

export function useTurnVoice({ scope, enabled, offline, hasImage, onDraft, onSend }: Options) {
  const toast = useToast()
  const [converting, setConverting] = useState(false)
  const controller = useRef<AbortController | null>(null)
  useEffect(() => {
    setConverting(false)
    const ac = new AbortController()
    controller.current = ac
    return () => ac.abort()
  }, [scope])
  const voice = useVoiceInput({
    enabled: enabled && !converting,
    offline,
    toast: (message) => toast.show(message),
    async onCaptured(capture) {
      const signal = controller.current?.signal
      if (!signal || signal.aborted) return
      setConverting(true)
      try {
        const raw = await voice.transcribe(capture.pcm)
        if (signal.aborted) return
        const route = routeTranscript({ text: raw, online: !offline, hasImage })
        if (route.kind === 'empty') return toast.show('صدایی تشخیص داده نشد.')
        onDraft(route.text)
        if (route.kind === 'draft') return toast.show('متن آماده‌ست. بعد از اتصال ارسالش کن.')
        let voice_id: string | undefined
        if (!hasImage && capture.audioBlob) {
          trackEvent('upload_attempt', { meta: { input_kind: 'voice' } })
          try {
            const result = await uploadTutorVoice(
              capture.audioBlob,
              capture.durationMs,
              capture.waveform,
              signal,
            )
            voice_id = result.voice_id
          } catch (e) {
            trackEvent('upload_error', { meta: { input_kind: 'voice' } })
            throw e
          }
        }
        if (!signal.aborted) onSend(route.text, voice_id)
      } catch (error) {
        if (!signal.aborted && !(error instanceof ApiError && error.status === 402))
          toast.show(errorMessage(error, 'تبدیل صدا ناموفق بود.'))
      } finally {
        if (!signal.aborted) setConverting(false)
      }
    },
  })
  return { voice, converting }
}
