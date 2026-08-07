import { useRef, useState } from 'react'
import { Box } from '@mui/material'
import { tokens } from '../../../theme/tokens'

export interface HeroSlide {
  src: string
  alt: string
}

/**
 * Snap-scrolling hero banner with dot indicators. Built for N slides even
 * though Home currently has one (the panda intro banner) — dropping in more
 * slides later needs no code changes.
 */
export function HeroCarousel({ slides }: { slides: HeroSlide[] }) {
  const [active, setActive] = useState(0)
  const trackRef = useRef<HTMLDivElement>(null)

  const onScroll = () => {
    const el = trackRef.current
    if (!el || slides.length <= 1) return
    const index = Math.round(el.scrollLeft / el.clientWidth)
    setActive(Math.max(0, Math.min(slides.length - 1, index)))
  }

  return (
    <Box sx={{ mb: '14px' }}>
      <Box
        ref={trackRef}
        onScroll={onScroll}
        sx={{
          display: 'flex',
          overflowX: 'auto',
          scrollSnapType: 'x mandatory',
          borderRadius: `${tokens.radiusLg}px`,
          '&::-webkit-scrollbar': { display: 'none' },
          scrollbarWidth: 'none',
        }}
      >
        {slides.map((slide) => (
          <Box
            key={slide.src}
            component="img"
            src={slide.src}
            alt={slide.alt}
            sx={{
              flex: '0 0 100%',
              width: '100%',
              aspectRatio: '16 / 9',
              objectFit: 'cover',
              scrollSnapAlign: 'start',
              borderRadius: `${tokens.radiusLg}px`,
            }}
          />
        ))}
      </Box>
      {slides.length > 1 && (
        <Box sx={{ display: 'flex', justifyContent: 'center', gap: '5px', mt: '9px' }}>
          {slides.map((slide, i) => (
            <Box
              key={slide.src}
              aria-hidden="true"
              sx={{
                width: i === active ? 16 : 6,
                height: 6,
                borderRadius: '99px',
                backgroundColor: i === active ? tokens.tealDark : tokens.neutral4,
                transition: 'width .2s ease, background-color .2s ease',
              }}
            />
          ))}
        </Box>
      )}
    </Box>
  )
}
