/** Steady reveal of streamed answer text.
 *
 * The chat gateway sends an answer in a handful of large chunks, so appending
 * each chunk as it lands makes whole paragraphs pop in at once. This buffers
 * what arrived and hands it to `emit` a few characters per tick instead. The
 * step grows with the backlog, so a big chunk is typed out in a couple of
 * seconds rather than at a fixed, ever-trailing pace.
 *
 * A trailing, not-yet-closed source marker («[من», «[منبع ۳»، «[منبع ۳،»)
 * is held back until its closing bracket arrives, and a complete marker is
 * emitted as one whole token. Mid-stream rendering therefore never shows a
 * dangling marker or turns a half token into an active link. Once the answer
 * is finished, an unfinished marker is dropped outright — the saved message
 * replaces the bubble right after `finish()`.
 *
 * `finish()` resolves once everything buffered has been typed — the caller
 * swaps in the saved message after that, not on top of a half-typed bubble.
 * `stop()` drops the buffer (error path); `flush()` emits it all at once.
 */

const TICK_MS = 30
// Each tick types 1/CATCH_UP_TICKS of the backlog, never fewer than MIN_STEP.
const CATCH_UP_TICKS = 20
const MIN_STEP = 3

/** Matches the tail of a citation marker that has not closed with `]` yet. */
const PARTIAL_CITATION_TAIL = /\[\s*(?:(?:م|من|منب|منبع)\s*(?:[0-9۰-۹]+(?:\s*[،,]\s*[0-9۰-۹]*)?)?)?$/
const COMPLETE_CITATION = /\[\s*منبع\s*[0-9۰-۹][0-9۰-۹،,\s]*\]/g

/** Index where a dangling partial citation starts, or -1. */
export function partialCitationStart(text: string): number {
  const open = text.lastIndexOf('[')
  if (open < 0) return -1
  return PARTIAL_CITATION_TAIL.test(text.slice(open)) ? open : -1
}

/** Code-point spans [start, end) of complete citation markers in `text`. */
function citationSpans(text: string): Array<[number, number]> {
  const spans: Array<[number, number]> = []
  COMPLETE_CITATION.lastIndex = 0
  for (const m of text.matchAll(COMPLETE_CITATION)) {
    const start = Array.from(text.slice(0, m.index ?? 0)).length
    const end = start + Array.from(m[0]).length
    spans.push([start, end])
  }
  return spans
}

/** Pick a step that never cuts inside a complete citation marker. */
function safeStep(chars: string[], want: number, spans: Array<[number, number]>): number {
  let step = Math.min(want, chars.length)
  if (step >= chars.length) return chars.length
  for (const [start, end] of spans) {
    if (step > start && step < end) {
      step = start > 0 ? start : end
      break
    }
  }
  return step
}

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
  let finishing = false

  const idle = () => {
    if (timer !== null) clearInterval(timer)
    timer = null
    const done = onIdle
    onIdle = null
    done?.()
  }

  const tick = () => {
    if (!pending) return idle()

    if (finishing) {
      // The stream ended: a marker that never closed is not a citation. Drop
      // it; the saved message that replaces this bubble carries the truth.
      const cut = partialCitationStart(pending)
      if (cut >= 0) pending = pending.slice(0, cut)
      if (!pending) return idle()
    }

    let work = pending
    let suffix = ''
    if (!finishing) {
      const cut = partialCitationStart(pending)
      if (cut >= 0) {
        // Hold the trailing partial marker and any whitespace directly before
        // it, so the rendered line never ends in a stray gap before the chip.
        let prefix = pending.slice(0, cut)
        const ws = /[ \t]+$/.exec(prefix)
        if (ws) prefix = prefix.slice(0, -ws[0].length)
        suffix = pending.slice(prefix.length)
        work = prefix
        if (!work) return // everything buffered is a marker prefix; wait
      }
    }

    const chars = Array.from(work)
    const want = Math.max(MIN_STEP, Math.ceil(chars.length / CATCH_UP_TICKS))
    const step = safeStep(chars, want, citationSpans(work))
    const head = chars.slice(0, step).join('')
    pending = chars.slice(step).join('') + suffix
    if (head) emit(head)
    if (finishing && !pending) idle()
  }

  const stop = () => {
    pending = ''
    finishing = false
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
      finishing = true
      if (timer === null && !pending) return Promise.resolve()
      if (timer === null) {
        tick()
        if (!pending) return Promise.resolve()
      }
      return new Promise<void>((resolve) => {
        onIdle = resolve
      })
    },
    stop,
    flush() {
      const rest = pending
      pending = ''
      finishing = false
      idle()
      if (rest) emit(rest)
    },
  }
}
