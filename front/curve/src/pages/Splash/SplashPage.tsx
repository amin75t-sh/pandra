import { useState } from 'react'
import { Box, Button } from '@mui/material'
import { useNavigate } from 'react-router-dom'
import { tokens } from '../../theme/tokens'
import onboardingTutor from '../../assets/img/authImg/on5.webp'
import onboardingPoints from '../../assets/img/authImg/on2.webp'
import onboardingStudy from '../../assets/img/authImg/on.webp'
import onboardingStart from '../../assets/img/authImg/Subtract.webp'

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
    title: '!پاندرا، معلم خصوصی تو',
    subtitle: 'هر چیزی که بلد نیستی، قدم‌به‌قدم باهات جلو میام.',
    color: tokens.accent,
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
// app spacing. Panel background/title/subtitle/dot colours turned out to
// exactly match this app's design-system roles (bg/fg/faint/neutral5), so
// they're pulled from `tokens` instead of being repeated as literals.
const PANEL_BG = tokens.bg
const TITLE_COLOR = tokens.fg
const SUBTITLE_COLOR = tokens.faint
const DOT_INACTIVE = tokens.neutral5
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
  const [active, setActive] = useState(0)

  // Deliberately not scroll/swipe-driven — the design wants slide changes to
  // come only from tapping a dot or "بعدی", so `active` is the single source
  // of truth and the strip below just animates to match it.
  function goTo(index: number) {
    setActive(index)
  }

  return (
    <Box sx={{ display: 'flex', flexDirection: 'column', height: '100dvh', overflow: 'hidden', bgcolor: PANEL_BG }}>
      <Box
        role="group"
        aria-label="آموزش شروع کار"
        sx={{ flex: 1, minHeight: 0, overflow: 'hidden', position: 'relative' }}
      >
        <Box
          sx={{
            // Explicit `ltr` here, not inherited — it's what makes slide
            // order along this strip deterministic (DOM order === visual
            // left-to-right order) instead of depending on how this app's
            // ambient RTL direction happens to affect a given flex row
            // (inconsistent — see the dots/chevron ordering below). Each
            // slide resets back to `rtl` for its own content.
            display: 'flex',
            direction: 'ltr',
            width: `${SLIDES.length * 100}%`,
            height: '100%',
            transform: `translateX(-${active * (100 / SLIDES.length)}%)`,
            transition: 'transform 320ms ease',
          }}
        >
        {SLIDES.map((slide, i) => {
          const isLast = i === LAST
          return (
            <Box
              key={slide.image}
              sx={{ flex: 'none', width: `${100 / SLIDES.length}%`, height: '100%', direction: 'rtl', display: 'flex', flexDirection: 'column', overflow: 'hidden' }}
            >
              <Box sx={{ flex: 1, minHeight: 0, position: 'relative' }}>
                <Box
                  component="img"
                  src={slide.image}
                  alt=""
                  draggable={false}
                  sx={
                    i === 0
                      ? {
                          position: 'absolute',
                          top: '-60px',
                          left: '47%',
                          transform: 'translateX(-50%)',
                          width: '581px',
                          maxWidth: 'none',
                          height: 'auto',
                          display: 'block',
                        }
                      : i === 1
                      ? {
                          position: 'absolute',
                          top: '60%',
                          left: '52%',
                          transform: 'translate(-50%, -50%)',
                          width: '120%',
                          maxWidth: 'none',
                          height: '120%',
                          objectFit: 'cover',
                          objectPosition: slide.focus,
                          display: 'block',
                        }
                      : i === 2
                      ? {
                          position: 'absolute',
                          top: '54%',
                          left: '48%',
                          transform: 'translate(-50%, -50%)',
                          width: '120%',
                          maxWidth: 'none',
                          height: '120%',
                          objectFit: 'cover',
                          objectPosition: slide.focus,
                          display: 'block',
                        }
                      : { width: '100%', height: '100%', objectFit: 'cover', objectPosition: slide.focus, display: 'block' }
                  }
                />
              </Box>

              <Box
                sx={{
                  position: 'relative',
                  zIndex: 1,
                  bgcolor: PANEL_BG,
                  px: '10px',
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
                <Box sx={{ fontSize: '15px', lineHeight: 1.5, color: SUBTITLE_COLOR, mt: '12px', mb: '12px', whiteSpace: 'nowrap' }}>
                  {slide.subtitle}
                </Box>

                <Box sx={{ display: 'flex', gap: '7px' }}>
                  {/* Reversed on purpose: this app's flex rows keep visual
                      order tied to DOM order, not the RTL `direction` —
                      confirmed by the "بعدی"/chevron swap above — so the
                      first slide's dot needs to be the *last* DOM child to
                      land on the right, reading right-to-left as `active`
                      advances. */}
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
                    gap: '4px',
                    transition: 'background-color 140ms ease',
                    '&:hover': { bgcolor: slide.colorHover },
                  }}
                >
                  {isLast ? (
                    '!شروع'
                  ) : (
                    <>
                      {/* This app's flex rows keep visual order tied to DOM
                          order, not the `dir` attribute above — so the
                          chevron has to be the last child to land on the
                          right, after "بعدی", matching the design. */}
                      بعدی
                      <NextChevron />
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
    </Box>
  )
}
