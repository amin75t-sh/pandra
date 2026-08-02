import { useRef } from 'react'
import type { KeyboardEvent } from 'react'

/**
 * Roving-tabindex keyboard handling for a horizontal `role="tablist"` /
 * `role="radiogroup"` — the ARIA authoring-practice pattern where only the
 * active item sits in the Tab order and ArrowLeft/ArrowRight/Home/End move
 * (and activate) among the rest.
 *
 * Declaring `role="tab"` without this makes things worse than not declaring
 * it: assistive tech expects arrow-key navigation on that role, and a plain
 * per-item Tab stop doesn't deliver it.
 *
 * Hardcoded for RTL, matching every screen in this app: the first DOM child
 * renders visually rightmost (reading-order start), so the *physical* right
 * arrow — which a user expects to move toward what's visually to its right —
 * must step to a LOWER index, the opposite of the LTR convention.
 */
export function useRovingTabs(count: number, activate: (index: number) => void) {
  const containerRef = useRef<HTMLElement | null>(null)

  function onKeyDown(e: KeyboardEvent<HTMLElement>, currentIndex: number) {
    let next: number | null = null
    if (e.key === 'ArrowRight') next = (currentIndex - 1 + count) % count
    else if (e.key === 'ArrowLeft') next = (currentIndex + 1) % count
    else if (e.key === 'Home') next = 0
    else if (e.key === 'End') next = count - 1
    if (next === null) return

    e.preventDefault()
    activate(next)
    const el = containerRef.current?.querySelectorAll<HTMLElement>('[role="tab"],[role="radio"]')[next]
    el?.focus()
  }

  return { containerRef, onKeyDown }
}
