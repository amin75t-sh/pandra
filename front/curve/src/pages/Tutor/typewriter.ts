/** Steady reveal of streamed answer text.
 *
 * The chat gateway sends an answer in a handful of large chunks, so appending
 * each chunk as it lands makes whole paragraphs pop in at once. This buffers
 * what arrived and hands it to `emit` a few characters per tick instead. The
 * step grows with the backlog, so a big chunk is typed out in a couple of
 * seconds rather than at a fixed, ever-trailing pace.
 *
 * `finish()` resolves once everything buffered has been typed — the caller
 * swaps in the saved message after that, not on top of a half-typed bubble.
 * `stop()` drops the buffer (error path); `flush()` emits it all at once.
 */

const TICK_MS = 30
// Each tick types 1/CATCH_UP_TICKS of the backlog, never fewer than MIN_STEP.
const CATCH_UP_TICKS = 20
const MIN_STEP = 3

export interface Typewriter {
  push: (delta: string) => void
  finish: () => Promise<void>
  stop: () => void
  flush: () => void
}

export function createTypewriter(emit: (text: string) => void): Typewriter {
  let pending = ''
  let timer: ReturnType<typeof setInterval> | null = null
  let onIdle: (() => void) | null = null

  const idle = () => {
    if (timer !== null) clearInterval(timer)
    timer = null
    const done = onIdle
    onIdle = null
    done?.()
  }

  const tick = () => {
    if (!pending) return idle()
    // Array.from splits by code point, so a step never cuts a surrogate pair.
    const chars = Array.from(pending)
    const step = Math.max(MIN_STEP, Math.ceil(chars.length / CATCH_UP_TICKS))
    pending = chars.slice(step).join('')
    emit(chars.slice(0, step).join(''))
  }

  const stop = () => {
    pending = ''
    idle()
  }

  return {
    push(delta) {
      if (!delta) return
      pending += delta
      if (timer === null) {
        tick()
        timer = setInterval(tick, TICK_MS)
      }
    },
    finish() {
      if (timer === null && !pending) return Promise.resolve()
      return new Promise<void>((resolve) => {
        onIdle = resolve
      })
    },
    stop,
    flush() {
      const rest = pending
      stop()
      if (rest) emit(rest)
    },
  }
}
