import { useCallback, useEffect, useRef, useState } from 'react'
import { Box, Typography } from '@mui/material'
import { tokens } from '../../theme/tokens'
import { AppIcon } from '../icons/AppIcon'
import type { IconName } from '../icons/AppIcon'
import type { Achievement } from '../api/accountApi'

interface Props {
  achievements: Achievement[]
}

/**
 * Horizontally scrolling achievements strip.
 *
 * The previous version was a bare overflow container: reachable only by
 * dragging, invisible to keyboard users, and with no hint that more badges
 * existed off-screen. This keeps the same look but makes it a real carousel —
 * a labelled listbox whose items are tabbable, arrow-key navigable, and
 * flanked by prev/next buttons that hide themselves at each end.
 */
export function AchievementCarousel({ achievements }: Props) {
  const trackRef = useRef<HTMLDivElement | null>(null)
  const [atStart, setAtStart] = useState(true)
  const [atEnd, setAtEnd] = useState(false)

  const sync = useCallback(() => {
    const el = trackRef.current
    if (!el) return
    // In RTL, scrollLeft runs negative in most engines — normalise to a
    // distance-from-start so the same arithmetic works in both directions.
    const offset = Math.abs(el.scrollLeft)
    const max = el.scrollWidth - el.clientWidth
    setAtStart(offset <= 1)
    setAtEnd(max <= 1 || offset >= max - 1)
  }, [])

  useEffect(() => {
    sync()
    const el = trackRef.current
    if (!el) return
    el.addEventListener('scroll', sync, { passive: true })
    window.addEventListener('resize', sync)
    return () => {
      el.removeEventListener('scroll', sync)
      window.removeEventListener('resize', sync)
    }
  }, [sync, achievements.length])

  // `direction` is reading-order: +1 = next (deeper into the list), -1 = previous.
  // The whole app is RTL-only, and spec-compliant browsers report a more
  // NEGATIVE `scrollLeft` as content scrolls further from the (visually
  // right-hand) start — so "next" is a negative `left` delta, the opposite of
  // what it would be in an LTR container.
  function scrollByCards(direction: 1 | -1) {
    const el = trackRef.current
    if (!el) return
    // One "page" is roughly the visible width, less a card so context carries over.
    const amount = Math.max(84, el.clientWidth - 84)
    el.scrollBy({ left: -direction * amount, behavior: 'smooth' })
  }

  const arrowSx = {
    flex: 'none',
    width: 26,
    height: 26,
    display: 'grid',
    placeItems: 'center',
    border: `1px solid ${tokens.border}`,
    borderRadius: '50%',
    backgroundColor: tokens.surface,
    color: tokens.tealDark,
    cursor: 'pointer',
    fontSize: 13,
    lineHeight: 1,
    '&:disabled': { opacity: 0.3, cursor: 'default' },
    '&:focus-visible': { outline: `2px solid ${tokens.teal}`, outlineOffset: 2 },
  } as const

  return (
    <Box sx={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
      <Box
        component="button"
        type="button"
        aria-label="دستاوردهای قبلی"
        disabled={atStart}
        onClick={() => scrollByCards(-1)}
        sx={arrowSx}
      >
        ›
      </Box>

      <Box
        ref={trackRef}
        className="ta-badge-row"
        role="listbox"
        aria-label="دستاوردها"
        tabIndex={0}
        onKeyDown={(e) => {
          if (e.key === 'ArrowLeft') {
            e.preventDefault()
            scrollByCards(1)
          }
          if (e.key === 'ArrowRight') {
            e.preventDefault()
            scrollByCards(-1)
          }
        }}
        sx={{
          display: 'flex',
          gap: '8px',
          overflowX: 'auto',
          scrollSnapType: 'x mandatory',
          scrollbarWidth: 'none',
          pb: '2px',
          '&::-webkit-scrollbar': { display: 'none' },
          '&:focus-visible': { outline: `2px solid ${tokens.teal}`, outlineOffset: 2, borderRadius: '12px' },
        }}
      >
        {achievements.map((b) => (
          <Box
            key={b.code}
            className="ta-badge"
            role="option"
            aria-selected={b.earned}
            // Locked badges still describe themselves — the goal is the point.
            aria-label={b.earned ? `${b.label} — به‌دست‌آمده` : `${b.label} — قفل`}
            sx={{
              flex: 'none',
              width: 76,
              p: '11px 6px',
              border: `1px solid ${tokens.border}`,
              borderRadius: '12px',
              backgroundColor: tokens.surface,
              textAlign: 'center',
              scrollSnapAlign: 'start',
              opacity: b.earned ? 1 : 0.42,
            }}
          >
            <Box
              sx={{
                width: 34,
                height: 34,
                m: '0 auto 6px',
                display: 'grid',
                placeItems: 'center',
                borderRadius: '50%',
                backgroundColor: b.earned ? tokens.aquaSoft : tokens.border,
                color: b.earned ? tokens.tealDark : tokens.muted,
              }}
            >
              <AppIcon name={b.icon as IconName} sx={{ '& svg': { width: 16, height: 16 } }} />
            </Box>
            <Typography component="small" sx={{ display: 'block', fontSize: 11, fontWeight: 600, lineHeight: 1.3 }}>
              {b.label}
            </Typography>
          </Box>
        ))}
      </Box>

      <Box
        component="button"
        type="button"
        aria-label="دستاوردهای بعدی"
        disabled={atEnd}
        onClick={() => scrollByCards(1)}
        sx={arrowSx}
      >
        ‹
      </Box>
    </Box>
  )
}
