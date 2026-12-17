/**
 * Hold-to-talk voice input state machine and gesture thresholds.
 *
 * Kept free of React/DOM so the gesture rules (Telegram-style hold, drag
 * toward inline-start to cancel in RTL, drag up to lock, 60 s cap) can be
 * unit-tested on Node. The hook wraps `voiceReducer` and the recorder.
 */

export type VoicePhase =
  | 'idle'
  | 'downloading'
  | 'recording'
  | 'locked'
  | 'transcribing'

/** Drag distance toward inline-start (visual right in the RTL composer) that cancels. */
export const CANCEL_THRESHOLD_PX = 88
/** Drag distance upward that locks the recording so the finger can rest. */
export const LOCK_THRESHOLD_PX = 56
/** A press shorter than this is a tap, not a voice message. */
export const TAP_MAX_MS = 500
/** Hard stop: recording auto-finishes at one minute. */
export const MAX_RECORDING_MS = 60_000

export interface VoiceState {
  phase: VoicePhase
  cancelArmed: boolean
  lockArmed: boolean
}

export const initialVoiceState: VoiceState = {
  phase: 'idle',
  cancelArmed: false,
  lockArmed: false,
}

export interface DragResult {
  offsetX: number
  offsetY: number
  cancelArmed: boolean
  lockArmed: boolean
}

/**
 * Classify a drag from the press origin. `dx > 0` means the finger moved to
 * the visual right, which is inline-start in the RTL composer and therefore
 * the natural cancel direction.
 */
export function classifyDrag(dx: number, dy: number): DragResult {
  return {
    offsetX: dx,
    offsetY: dy,
    cancelArmed: dx >= CANCEL_THRESHOLD_PX,
    lockArmed: -dy >= LOCK_THRESHOLD_PX,
  }
}

export function isShortTap(durationMs: number): boolean {
  return durationMs < TAP_MAX_MS
}

/** `0:07`, `1:05` — the recording timer's `m:ss` label. */
export function formatRecordingTime(elapsedMs: number): string {
  const totalSeconds = Math.max(0, Math.floor(elapsedMs / 1000))
  const minutes = Math.floor(totalSeconds / 60)
  const seconds = totalSeconds % 60
  return `${minutes}:${String(seconds).padStart(2, '0')}`
}

export type VoiceEvent =
  | { type: 'press' }
  | { type: 'drag'; dx: number; dy: number }
  | { type: 'release'; elapsedMs: number }
  | { type: 'tick'; elapsedMs: number }
  | { type: 'send' }
  | { type: 'cancel' }
  | { type: 'transcribe-done' }
  | { type: 'download-start' }
  | { type: 'download-done' }
  | { type: 'download-error' }

export function voiceReducer(state: VoiceState, event: VoiceEvent): VoiceState {
  switch (event.type) {
    case 'press':
      if (state.phase !== 'idle') return state
      return { phase: 'recording', cancelArmed: false, lockArmed: false }

    case 'drag': {
      if (state.phase !== 'recording') return state
      const drag = classifyDrag(event.dx, event.dy)
      if (drag.cancelArmed) return initialVoiceState
      if (drag.lockArmed) {
        return { phase: 'locked', cancelArmed: false, lockArmed: true }
      }
      return { phase: 'recording', cancelArmed: false, lockArmed: false }
    }

    case 'release':
      if (state.phase !== 'recording') return state
      if (isShortTap(event.elapsedMs)) return initialVoiceState
      return { phase: 'transcribing', cancelArmed: false, lockArmed: false }

    case 'tick':
      if (state.phase !== 'recording' && state.phase !== 'locked') return state
      if (event.elapsedMs >= MAX_RECORDING_MS) {
        return { phase: 'transcribing', cancelArmed: false, lockArmed: false }
      }
      return state

    case 'send':
      if (state.phase !== 'locked') return state
      return { phase: 'transcribing', cancelArmed: false, lockArmed: false }

    case 'cancel':
      if (state.phase !== 'recording' && state.phase !== 'locked') return state
      return initialVoiceState

    case 'transcribe-done':
      if (state.phase !== 'transcribing') return state
      return initialVoiceState

    case 'download-start':
      if (state.phase !== 'idle') return state
      return { phase: 'downloading', cancelArmed: false, lockArmed: false }

    case 'download-done':
    case 'download-error':
      if (state.phase !== 'downloading') return state
      return initialVoiceState
  }
}
