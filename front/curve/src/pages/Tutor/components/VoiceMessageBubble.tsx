import { useEffect, useRef, useState } from 'react'
import Box from '@mui/material/Box'
import Typography from '@mui/material/Typography'
import { tokens } from '../../../theme/tokens'
import { AppIcon } from '../../../shared/icons/AppIcon'
import { formatRecordingTime } from '../../../shared/voice/voiceState'

const DEFAULT_WAVEFORM = [
  24, 42, 68, 36, 80, 56, 30, 72, 92, 48, 64, 34, 78, 52,
  86, 44, 60, 28, 74, 90, 50, 38, 66, 46, 58, 32, 40, 26,
]

// Single active audio element across all voice bubbles so two never play over each other.
let activeAudio: HTMLAudioElement | null = null

export interface VoiceMessageBubbleProps {
  /** Playback URL (either temporary `blob:` or signed `/api/app/tutor/voices/...`). */
  url?: string | null
  durationMs?: number | null
  waveform?: number[] | null
  /** Transcribed text revealed behind the «متن» toggle (hidden while empty). */
  transcript?: string
  /** Error message when transcription/upload/send failed or audio was silent. */
  error?: string | null
  /** Present when the failed clip can be retried (network/decode failure). */
  onRetry?: () => void
  /** Present when the failed bubble can be dismissed by the learner. */
  onDelete?: () => void
}

/**
 * Telegram-style voice note bubble rendered inside a Tutor user message:
 * play/pause, interactive seekable waveform, duration clock, optional
 * «متن» transcript toggle, and inline error/retry/delete controls.
 */
export function VoiceMessageBubble({
  url,
  durationMs,
  waveform,
  transcript,
  error,
  onRetry,
  onDelete,
}: VoiceMessageBubbleProps) {
  const audioRef = useRef<HTMLAudioElement | null>(null)
  const [playing, setPlaying] = useState(false)
  const [currentMs, setCurrentMs] = useState(0)
  const [totalMs, setTotalMs] = useState(durationMs ?? 0)
  const [showText, setShowText] = useState(false)

  const bars = waveform && waveform.length > 0 ? waveform : DEFAULT_WAVEFORM
  const cleanTranscript = (transcript ?? '').trim()
  const effectiveTotalMs = totalMs > 0 ? totalMs : (durationMs ?? 0)
  const progress = effectiveTotalMs > 0 ? Math.min(1, currentMs / effectiveTotalMs) : 0

  useEffect(() => {
    if (durationMs && durationMs > 0) setTotalMs(durationMs)
  }, [durationMs])

  useEffect(() => {
    const audio = audioRef.current
    return () => {
      if (audio) {
        audio.pause()
        if (activeAudio === audio) activeAudio = null
      }
    }
  }, [])

  function togglePlay() {
    if (!url) return
    let audio = audioRef.current
    if (!audio || audio.src !== url) {
      if (audio) {
        audio.pause()
        if (activeAudio === audio) activeAudio = null
      }
      audio = new Audio(url)
      audio.preload = 'metadata'
      audio.onloadedmetadata = () => {
        if (Number.isFinite(audio!.duration) && audio!.duration > 0) {
          setTotalMs(Math.round(audio!.duration * 1000))
        }
      }
      audio.ontimeupdate = () => {
        setCurrentMs(Math.round(audio!.currentTime * 1000))
      }
      audio.onended = () => {
        setPlaying(false)
        setCurrentMs(0)
        if (activeAudio === audio) activeAudio = null
      }
      audio.onpause = () => {
        setPlaying(false)
      }
      audio.onplay = () => {
        setPlaying(true)
      }
      audioRef.current = audio
    }

    if (playing) {
      audio.pause()
      return
    }
    if (activeAudio && activeAudio !== audio) {
      activeAudio.pause()
    }
    activeAudio = audio
    void audio.play().catch(() => {
      setPlaying(false)
    })
  }

  function seekToRatio(ratio: number) {
    const audio = audioRef.current
    const clamped = Math.max(0, Math.min(1, ratio))
    if (audio && Number.isFinite(audio.duration) && audio.duration > 0) {
      audio.currentTime = clamped * audio.duration
      setCurrentMs(Math.round(audio.currentTime * 1000))
    } else if (effectiveTotalMs > 0) {
      setCurrentMs(Math.round(clamped * effectiveTotalMs))
    }
  }

  return (
    <Box sx={{ display: 'flex', flexDirection: 'column', gap: '8px', minWidth: 210, maxWidth: '100%' }}>
      <Box sx={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
        <Box
          component="button"
          type="button"
          aria-label={playing ? 'توقف پخش ویس' : 'پخش ویس'}
          disabled={!url}
          onClick={togglePlay}
          sx={{
            width: 36,
            height: 36,
            p: 0,
            flexShrink: 0,
            border: 0,
            borderRadius: '50%',
            display: 'grid',
            placeItems: 'center',
            backgroundColor: error ? tokens.error : tokens.accent,
            color: tokens.accentOn,
            cursor: url ? 'pointer' : 'default',
            opacity: url ? 1 : 0.5,
            boxShadow: 'none',
          }}
        >
          <AppIcon name={playing ? 'pause' : 'play'} sx={{ '& svg': { width: 16, height: 16 } }} />
        </Box>

        <Box sx={{ flex: 1, minWidth: 0, display: 'flex', flexDirection: 'column', gap: '4px' }}>
          <Box
            role="slider"
            aria-label="نوار زمان ویس"
            aria-valuemin={0}
            aria-valuemax={Math.round(effectiveTotalMs / 1000)}
            aria-valuenow={Math.round(currentMs / 1000)}
            tabIndex={url ? 0 : -1}
            onClick={(e) => {
              const rect = e.currentTarget.getBoundingClientRect()
              if (rect.width <= 0) return
              // RTL container: bar 0 sits on the right (inline-start).
              const fromRight = rect.right - e.clientX
              seekToRatio(fromRight / rect.width)
            }}
            sx={{
              display: 'flex',
              alignItems: 'center',
              gap: '2px',
              height: 24,
              cursor: url ? 'pointer' : 'default',
            }}
          >
            {bars.map((height, idx) => {
              const barRatio = (idx + 0.5) / bars.length
              const active = playing || currentMs > 0 ? barRatio <= progress : false
              const px = Math.max(4, Math.round(4 + (Math.max(0, Math.min(100, height)) / 100) * 18))
              return (
                <Box
                  key={idx}
                  sx={{
                    flex: 1,
                    minWidth: 2,
                    maxWidth: 4,
                    height: `${px}px`,
                    borderRadius: '9999px',
                    backgroundColor: active
                      ? error
                        ? tokens.error
                        : tokens.accent
                      : tokens.borderStrong,
                    opacity: active ? 1 : 0.55,
                    transition: 'background-color 100ms linear',
                  }}
                />
              )
            })}
          </Box>

          <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: '8px' }}>
            <Typography
              sx={{
                m: 0,
                fontSize: 11,
                fontVariantNumeric: 'tabular-nums',
                color: error ? tokens.error : tokens.muted,
                lineHeight: 1.2,
              }}
            >
              {playing || currentMs > 0
                ? formatRecordingTime(currentMs)
                : formatRecordingTime(effectiveTotalMs)}
            </Typography>

            {cleanTranscript && !error && (
              <Box
                component="button"
                type="button"
                aria-expanded={showText}
                aria-label={showText ? 'بستن متن ویس' : 'نمایش متن ویس'}
                onClick={() => setShowText((v) => !v)}
                sx={{
                  px: '7px',
                  py: '2px',
                  border: `1px solid ${showText ? tokens.accent : tokens.border}`,
                  borderRadius: '9999px',
                  backgroundColor: showText ? tokens.accentSoft : tokens.surface,
                  color: showText ? tokens.accent : tokens.muted,
                  fontSize: 10.5,
                  fontWeight: 700,
                  lineHeight: 1.4,
                  cursor: 'pointer',
                  boxShadow: 'none',
                  fontFamily: 'inherit',
                }}
              >
                {showText ? 'بستن متن' : 'متن'}
              </Box>
            )}
          </Box>
        </Box>
      </Box>

      {showText && cleanTranscript && !error && (
        <Typography
          component="p"
          sx={{
            m: 0,
            pt: '6px',
            borderTop: `1px solid ${tokens.border}`,
            fontSize: 12.5,
            lineHeight: 1.7,
            color: tokens.fg,
            whiteSpace: 'pre-wrap',
          }}
        >
          {cleanTranscript}
        </Typography>
      )}

      {error && (
        <Box
          sx={{
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            gap: '8px',
            pt: '6px',
            borderTop: `1px solid ${tokens.errorBorder}`,
          }}
        >
          <Typography sx={{ m: 0, fontSize: 11.5, color: tokens.error, fontWeight: 600 }}>
            {error}
          </Typography>
          <Box sx={{ display: 'flex', alignItems: 'center', gap: '6px', flexShrink: 0 }}>
            {onRetry && (
              <Box
                component="button"
                type="button"
                onClick={onRetry}
                sx={{
                  px: '8px',
                  py: '3px',
                  border: `1px solid ${tokens.border}`,
                  borderRadius: '8px',
                  backgroundColor: tokens.surface,
                  color: tokens.fg,
                  fontSize: 11,
                  fontWeight: 700,
                  cursor: 'pointer',
                  boxShadow: 'none',
                  fontFamily: 'inherit',
                }}
              >
                تلاش مجدد
              </Box>
            )}
            {onDelete && (
              <Box
                component="button"
                type="button"
                aria-label="حذف ویس ناموفق"
                onClick={onDelete}
                sx={{
                  width: 26,
                  height: 26,
                  p: 0,
                  border: `1px solid ${tokens.border}`,
                  borderRadius: '8px',
                  display: 'grid',
                  placeItems: 'center',
                  backgroundColor: tokens.surface,
                  color: tokens.error,
                  cursor: 'pointer',
                  boxShadow: 'none',
                }}
              >
                <AppIcon name="trash" sx={{ '& svg': { width: 13, height: 13 } }} />
              </Box>
            )}
          </Box>
        </Box>
      )}
    </Box>
  )
}
