import { useRef } from 'react'
import Box from '@mui/material/Box'
import Typography from '@mui/material/Typography'
import { tokens } from '../../../theme/tokens'
import { AppIcon } from '../../../shared/icons/AppIcon'
import { CANCEL_THRESHOLD_PX, formatRecordingTime } from '../../../shared/voice/voiceState'
import type { VoiceInputController } from '../../../shared/voice/useVoiceInput'

const WAVE_BARS = [0.35, 0.7, 1, 0.55, 0.85, 0.4]

/** Hold-to-talk microphone button with pointer capture for touch + mouse. */
export function VoiceMicButton({
  voice,
  size = 42,
  disabled = false,
}: {
  voice: VoiceInputController
  size?: number
  disabled?: boolean
}) {
  const pointerId = useRef<number | null>(null)
  const active = voice.phase === 'recording' || voice.phase === 'locked'
  const busy = voice.phase === 'downloading' || voice.phase === 'transcribing'

  return (
    <Box
      component="button"
      type="button"
      aria-label={active ? 'در حال ضبط صدا' : 'ورودی صوتی'}
      disabled={disabled || busy}
      onContextMenu={(e) => e.preventDefault()}
      onPointerDown={(e) => {
        if (disabled || busy) return
        e.preventDefault()
        pointerId.current = e.pointerId
        try {
          e.currentTarget.setPointerCapture(e.pointerId)
        } catch {
          /* pointer capture is best-effort */
        }
        voice.pressStart(e.clientX, e.clientY)
      }}
      onPointerMove={(e) => {
        if (pointerId.current !== e.pointerId) return
        voice.dragTo(e.clientX, e.clientY)
      }}
      onPointerUp={(e) => {
        if (pointerId.current !== e.pointerId) return
        pointerId.current = null
        try {
          e.currentTarget.releasePointerCapture(e.pointerId)
        } catch {
          /* already released */
        }
        voice.pressEnd()
      }}
      onPointerCancel={(e) => {
        if (pointerId.current !== e.pointerId) return
        pointerId.current = null
        voice.pressEnd()
      }}
      sx={{
        width: size,
        height: size,
        p: 0,
        flexShrink: 0,
        border: `1px solid ${active ? tokens.error : tokens.border}`,
        borderRadius: '10px',
        display: 'grid',
        placeItems: 'center',
        color: active ? tokens.error : tokens.fg,
        backgroundColor: active ? tokens.errorSoft : tokens.surface,
        boxShadow: 'none',
        cursor: disabled || busy ? 'default' : 'pointer',
        opacity: disabled ? 0.5 : 1,
        touchAction: 'none',
        userSelect: 'none',
      }}
    >
      <AppIcon name="mic" sx={{ '& svg': { width: size * 0.48, height: size * 0.48 } }} />
    </Box>
  )
}

/**
 * Minimal recording strip shown above the Tutor composer:
 * download progress, live recording (hold/locked) with cancel + send, and
 * the short transcription status. Colours come only from design tokens.
 */
export function VoiceComposerBar({ voice }: { voice: VoiceInputController }) {
  if (!voice.supported || voice.phase === 'idle') return null

  if (voice.phase === 'downloading') {
    return (
      <Box
        sx={{
          display: 'flex',
          alignItems: 'center',
          gap: '10px',
          px: '12px',
          py: '8px',
          borderRadius: '10px',
          border: `1px solid ${tokens.border}`,
          backgroundColor: tokens.surface,
        }}
      >
        <Typography sx={{ m: 0, fontSize: 12, fontWeight: 700, color: tokens.fg, flexShrink: 0 }}>
          در حال آماده‌سازی تایپ صوتی… {voice.progress}٪
        </Typography>
        <Box
          sx={{
            flex: 1,
            height: 6,
            borderRadius: '9999px',
            backgroundColor: tokens.surfaceSunk,
            overflow: 'hidden',
          }}
        >
          <Box
            sx={{
              width: `${voice.progress}%`,
              height: '100%',
              backgroundColor: tokens.accent,
              transition: 'width 120ms linear',
            }}
          />
        </Box>
        <Box
          component="button"
          type="button"
          aria-label="لغو دانلود"
          onClick={voice.cancelDownload}
          sx={{
            width: 24,
            height: 24,
            p: 0,
            border: 0,
            borderRadius: '8px',
            display: 'grid',
            placeItems: 'center',
            backgroundColor: tokens.surfaceSunk,
            color: tokens.muted,
            cursor: 'pointer',
            boxShadow: 'none',
          }}
        >
          <AppIcon name="close" sx={{ '& svg': { width: 14, height: 14 } }} />
        </Box>
      </Box>
    )
  }

  if (voice.phase === 'transcribing') {
    return (
      <Box
        sx={{
          display: 'flex',
          alignItems: 'center',
          gap: '8px',
          px: '12px',
          py: '8px',
          borderRadius: '10px',
          backgroundColor: tokens.accentSoft,
        }}
      >
        <Typography sx={{ m: 0, fontSize: 12, fontWeight: 700, color: tokens.accent }}>
          {voice.transcribingLabel ?? 'در حال تبدیل صدا…'}
        </Typography>
      </Box>
    )
  }

  // recording | locked
  const locked = voice.phase === 'locked'
  const amp = Math.max(0.15, Math.min(1, voice.amplitude))
  const draggingCancel = !locked && voice.drag.offsetX >= CANCEL_THRESHOLD_PX * 0.4
  return (
    <Box
      sx={{
        display: 'flex',
        alignItems: 'center',
        gap: '10px',
        px: '12px',
        py: '8px',
        borderRadius: '10px',
        border: `1px solid ${draggingCancel ? tokens.errorBorder : tokens.border}`,
        backgroundColor: tokens.surface,
      }}
    >
      <Box
        sx={{
          width: 8,
          height: 8,
          borderRadius: '50%',
          flexShrink: 0,
          backgroundColor: tokens.error,
          animation: 'voicePulse 1s ease-in-out infinite',
          '@keyframes voicePulse': {
            '0%, 100%': { opacity: 1 },
            '50%': { opacity: 0.35 },
          },
        }}
      />
      <Typography
        sx={{
          m: 0,
          fontSize: 13,
          fontWeight: 700,
          fontVariantNumeric: 'tabular-nums',
          color: tokens.fg,
          minWidth: 34,
        }}
      >
        {formatRecordingTime(voice.elapsedMs)}
      </Typography>
      <Box
        aria-hidden="true"
        sx={{ display: 'flex', alignItems: 'center', gap: '2px', height: 18, flexShrink: 0 }}
      >
        {WAVE_BARS.map((factor, index) => (
          <Box
            key={index}
            sx={{
              width: 3,
              borderRadius: 2,
              backgroundColor: locked ? tokens.accent : tokens.error,
              height: `${Math.round(4 + factor * amp * 14)}px`,
              transition: 'height 80ms linear',
            }}
          />
        ))}
      </Box>
      <Typography
        sx={{
          m: 0,
          flex: 1,
          minWidth: 0,
          fontSize: 11.5,
          color: draggingCancel ? tokens.error : tokens.muted,
          whiteSpace: 'nowrap',
          overflow: 'hidden',
          textOverflow: 'ellipsis',
        }}
      >
        {locked
          ? 'ضبط قفل شد'
          : draggingCancel
            ? 'ادامه دهید تا لغو شود…'
            : 'برای لغو به راست بکشید · برای قفل به بالا بکشید'}
      </Typography>
      {locked ? (
        <>
          <Box
            component="button"
            type="button"
            aria-label="لغو ضبط"
            onClick={voice.lockedCancel}
            sx={{
              width: 32,
              height: 32,
              p: 0,
              flexShrink: 0,
              border: `1px solid ${tokens.border}`,
              borderRadius: '10px',
              display: 'grid',
              placeItems: 'center',
              backgroundColor: tokens.surface,
              color: tokens.error,
              cursor: 'pointer',
              boxShadow: 'none',
            }}
          >
            <AppIcon name="trash" sx={{ '& svg': { width: 16, height: 16 } }} />
          </Box>
          <Box
            component="button"
            type="button"
            aria-label="ارسال صدا"
            onClick={voice.lockedSend}
            sx={{
              width: 32,
              height: 32,
              p: 0,
              flexShrink: 0,
              border: 0,
              borderRadius: '10px',
              display: 'grid',
              placeItems: 'center',
              backgroundColor: tokens.accent,
              color: tokens.accentOn,
              cursor: 'pointer',
              boxShadow: 'none',
            }}
          >
            <AppIcon name="send" sx={{ '& svg': { width: 16, height: 16 } }} />
          </Box>
        </>
      ) : (
        <AppIcon
          name="lock"
          sx={{ flexShrink: 0, color: tokens.muted, opacity: 0.6, '& svg': { width: 14, height: 14 } }}
        />
      )}
    </Box>
  )
}
