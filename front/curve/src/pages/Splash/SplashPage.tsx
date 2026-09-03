import { useCallback, useEffect, useRef, useState } from 'react'
import { Box, Button } from '@mui/material'
import { useNavigate } from 'react-router-dom'
import onboardingTutor from '../../assets/img/authImg/on5.svg'
import onboardingPoints from '../../assets/img/authImg/on2.svg'
import onboardingStudy from '../../assets/img/authImg/on.svg'
import onboardingStart from '../../assets/img/authImg/Subtract.svg'

interface Slide {
  image: string
  /** CSS `object-position` — each illustration is framed differently. */
  focus: string
  title: string
  subtitle: string
  color: string
  colorHover: string
}

// One-off illustration accents pulled straight from the design file — each
// panel was painted against its own artwork, not the app's semantic palette.
// Slide 1's green happens to equal tokens.accent; the rest have no existing
// role, so all four stay literal for a faithful match.
const SLIDES: Slide[] = [
  {
    image: onboardingTutor,
    focus: 'center 20%',
    title: 'پاندرا، معلم خصوصی تو!',
    subtitle: 'هر چیزی که بلد نیستی، قدم‌به‌قدم باهات جلو میام.',
    color: '#4D8678',
    colorHover: '#43756A',
  },
  {
    image: onboardingPoints,
    focus: 'center 20%',
    title: 'امتیازها فقط یه عدد نیستن',
    subtitle: 'درس بخون، مطالعه کن، امتیاز بگیر، چیزای جدید باز کن.',
    color: '#68AEC2',
    colorHover: '#5B9CB0',
  },
  {
    image: onboardingStudy,
    focus: 'center 20%',
    title: 'با پاندرا درس خوندن راحت‌تره',
    subtitle: 'درس بخون، امتیازت رو بالا ببر و از بقیه جلو بزن.',
    color: '#D2A361',
    colorHover: '#BD9256',
  },
  {
    image: onboardingStart,
    focus: 'center 30%',
    title: 'وقتشه شروع کنیم',
    subtitle: 'مسیرت آماده‌ست. فقط اولین قدم رو بردار.',
    color: '#5763BE',
    colorHover: '#4B56A8',
  },
]

const LAST = SLIDES.length - 1

// The design file is a 274px-wide artboard; every px value below is that
// artboard's number × 1.4 (rounded), scaled to a ~390px phone baseline so
// proportions match the source exactly instead of falling back to generic
// app spacing. Panel background/title colour intentionally use the design's
// own literals (#F9F9F9 card, #2C2C2C title, #808080 subtitle) rather than
// `tokens.bg`/`fg`/`muted`, which run slightly darker/greener in this app.
const PANEL_BG = '#F9F9F9'
const TITLE_COLOR = '#2C2C2C'
const SUBTITLE_COLOR = '#808080'
const DOT_INACTIVE = '#B2B2B2'
const ART_OVERLAP = 17 // 12px × 1.4 — panel rides up over the art on every slide
const DOME_LIFT = 50 // 36px × 1.4 — slide 4's extra scallop, on top of ART_OVERLAP
const DOME_RADIUS = '50% 50% 0 0 / 50px 50px 0 0' // 36px × 1.4

/** Forward chevron — the design isolates this button as an LTR island so the
 * arrow always points toward "next" regardless of the page's RTL direction. */
function NextChevron() {
  return (
    <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round">
      <path d="M9 6l6 6-6 6" />
    </svg>
  )
}

/**
 * Onboarding carousel — four panda-illustrated panels introducing the app,
 * ending on the phone/OTP entry point. Both the first-time "شروع!" CTA and a
 * returning-user text link land on `/phone`; the OTP flow itself decides
 * whether the number is new or existing (the design has no returning-user
 * path — that link is kept so login isn't regressed behind four swipes).
 */
export function SplashPage() {
  const nav = useNavigate()
  const trackRef = useRef<HTMLDivElement | null>(null)
  const [active, setActive] = useState(0)

  const sync = useCallback(() => {
    const el = trackRef.current
    if (!el || el.clientWidth === 0) return
    // Same RTL normalisation as AchievementCarousel: scrollLeft runs negative
    // as the reading-order position advances, so distance-from-start is abs().
    const offset = Math.abs(el.scrollLeft)
    setActive(Math.round(offset / el.clientWidth))
  }, [])

  useEffect(() => {
    const el = trackRef.current
    if (!el) return
    el.addEventListener('scroll', sync, { passive: true })
    window.addEventListener('resize', sync)
    return () => {
      el.removeEventListener('scroll', sync)
      window.removeEventListener('resize', sync)
    }
  }, [sync])

  function goTo(index: number) {
    const el = trackRef.current
    if (!el) return
    el.scrollTo({ left: -index * el.clientWidth, behavior: 'smooth' })
  }

  return (
    <Box sx={{ display: 'flex', flexDirection: 'column', height: '100dvh', overflow: 'hidden', bgcolor: PANEL_BG }}>
      <Box
        ref={trackRef}
        role="group"
        aria-label="آموزش شروع کار"
        sx={{
          flex: 1,
          minHeight: 0,
          display: 'flex',
          overflowX: 'auto',
          overflowY: 'hidden',
          scrollSnapType: 'x mandatory',
          scrollbarWidth: 'none',
          '&::-webkit-scrollbar': { display: 'none' },
        }}
      >
        {SLIDES.map((slide, i) => {
          const isLast = i === LAST
          return (
            <Box
              key={slide.image}
              sx={{ flex: 'none', width: '100%', height: '100%', scrollSnapAlign: 'start', display: 'flex', flexDirection: 'column', overflow: 'hidden' }}
            >
              <Box sx={{ flex: 1, minHeight: 0, position: 'relative' }}>
                <Box
                  component="img"
                  src={slide.image}
                  alt=""
                  draggable={false}
                  sx={{ width: '100%', height: '100%', objectFit: 'cover', objectPosition: slide.focus, display: 'block' }}
                />
              </Box>

              <Box
                sx={{
                  position: 'relative',
                  zIndex: 1,
                  bgcolor: PANEL_BG,
                  px: '17px',
                  pt: isLast ? '66px' : '15px',
                  pb: '46px',
                  display: 'flex',
                  flexDirection: 'column',
                  alignItems: 'center',
                  textAlign: 'center',
                  mt: isLast ? `-${ART_OVERLAP + DOME_LIFT}px` : `-${ART_OVERLAP}px`,
                  ...(isLast ? { borderRadius: DOME_RADIUS } : {}),
                }}
              >
                <Box component="h1" sx={{ m: 0, fontSize: '20px', fontWeight: 600, lineHeight: 1.4, color: TITLE_COLOR }}>
                  {slide.title}
                </Box>
                <Box sx={{ fontSize: '15px', lineHeight: 1.5, color: SUBTITLE_COLOR, mt: '13px', maxWidth: 300 }}>
                  {slide.subtitle}
                </Box>

                <Box sx={{ display: 'flex', gap: '7px', mt: '11px' }}>
                  {SLIDES.map((s, dotIndex) => (
                    <Box
                      key={s.image}
                      component="button"
                      type="button"
                      aria-label={`اسلاید ${dotIndex + 1}`}
                      aria-current={dotIndex === active}
                      onClick={() => goTo(dotIndex)}
                      sx={{
                        p: 0,
                        border: 0,
                        cursor: 'pointer',
                        width: dotIndex === active ? '43px' : '18px',
                        height: '8px',
                        borderRadius: 999,
                        bgcolor: dotIndex === active ? slide.color : DOT_INACTIVE,
                        transition: 'width 160ms ease, background-color 160ms ease',
                      }}
                    />
                  ))}
                </Box>

                <Button
                  type="button"
                  disableElevation
                  fullWidth
                  onClick={() => (isLast ? nav('/phone') : goTo(i + 1))}
                  dir={isLast ? undefined : 'ltr'}
                  sx={{
                    mt: '13px',
                    height: '44px',
                    borderRadius: '22px',
                    bgcolor: slide.color,
                    color: '#F9F9F9',
                    fontSize: '17px',
                    fontWeight: 500,
                    lineHeight: 1,
                    gap: '10px',
                    transition: 'background-color 140ms ease',
                    '&:hover': { bgcolor: slide.colorHover },
                  }}
                >
                  {isLast ? (
                    'شروع!'
                  ) : (
                    <>
                      {/* DOM order looks backwards, but this app's global RTL
                          CSS mirrors flex row order regardless of the `dir`
                          attribute above — swapped so "بعدی" renders left of
                          the rightward chevron, matching the design. */}
                      <NextChevron />
                      بعدی
                    </>
                  )}
                </Button>

                {isLast && (
                  <Box
                    component="button"
                    type="button"
                    onClick={() => nav('/phone')}
                    sx={{
                      mt: '13px',
                      p: 0,
                      border: 0,
                      background: 'none',
                      cursor: 'pointer',
                      fontSize: '15px',
                      color: SUBTITLE_COLOR,
                    }}
                  >
                    قبلاً حساب دارم
                  </Box>
                )}
              </Box>
            </Box>
          )
        })}
      </Box>
    </Box>
  )
}
