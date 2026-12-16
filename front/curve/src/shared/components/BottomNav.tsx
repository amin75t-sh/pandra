import { Box } from '@mui/material'
import { NavLink } from 'react-router-dom'
import { cn } from '../../utils/cn'
import { useSupportsNativeBlocker, APP_BLOCKER_URL } from '../hooks/useInAppHost'
import { NavIcon } from './NavIcon'
import type { NavIconName } from './NavIcon'
import {
  BOTTOM_NAV_HEIGHT,
  BOTTOM_SAFE_AREA,
  FIXED_APP_SURFACE_WIDTH,
} from '../../theme/layout'
import { space, tokens } from '../../theme/tokens'

export type NavKey = 'home' | 'roadmap' | 'focus' | 'chat' | 'profile'

export interface BottomNavProps {
  /** Highlight the matching tab. Omit for the subtle (non-highlighted) variant. */
  active?: NavKey
  /** `subtle` keeps the bar opaque but shows no active tab (used on /quiz). */
  subtle?: boolean
}

interface Tab {
  key: NavKey
  label: string
  icon: NavIconName
  href: string
}

const TABS: Tab[] = [
  { key: 'home', label: 'خانه', icon: 'home', href: '/app/home' },
  { key: 'roadmap', label: 'درسنامه', icon: 'roadmap', href: '/app/roadmap' },
  { key: 'focus', label: 'تمرکز', icon: 'focus', href: '/app/focus' },
  { key: 'chat', label: 'چت', icon: 'chat', href: '/app/tutor' },
  { key: 'profile', label: 'پروفایل', icon: 'profile', href: '/app/profile' },
]

/**
 * Fixed 5-tab navigation, matching the Figma `Navigation` component
 * (node 47:797, variant `Thme=Light`) measurement for measurement.
 *
 * The bar is attached to the bottom edge — 64px tall, Nutral/3 ground, top
 * corners rounded 16px, no border and no shadow. It is not a floating pill.
 *
 * The active tab is a 56x56 Primery/2 square with a 4px Nutral/2 ring, radius
 * 20px, holding a 24px icon and **no label**. Because 56 + 12px bottom padding
 * exceeds the 64px bar, it deliberately protrudes above the top edge; an extra
 * 8px margin-bottom on the active tab's link lifts it further still, so it
 * reads as floating above the bar rather than merely poking out of it. The
 * ring is what reads as a cutout against the page. Inactive tabs are a 24px
 * icon over an 11px Vazirmatn Regular label in Nutral/7.
 *
 * Built on <NavLink>, so each tab is a real link: focusable in tab order,
 * activatable with Enter, openable in a new tab. The `subtle` variant (quiz)
 * shows the bar without a highlighted tab.
 *
 * Inside the Android app, Focus is a native screen rather than a route: that
 * tab becomes a plain <a> to the App Blocker's custom scheme, which the TWA
 * hands to Android. A link rather than a redirect from /app/focus on purpose —
 * the web stays on the page it was on, so returning from the native screen
 * can't bounce straight back into it. Myket builds have no App Blocker, so
 * there the Focus tab stays an ordinary route to the web timer.
 */
export function BottomNav({ active, subtle }: BottomNavProps) {
  const hasNativeBlocker = useSupportsNativeBlocker()

  return (
    <Box
      component="nav"
      className={cn('ta-bottom-nav', subtle && 'ta-bottom-nav--subtle')}
      aria-label="ناوبری اصلی"
      sx={{
        position: 'fixed',
        insetInlineStart: '50%',
        bottom: 0,
        transform: 'translateX(-50%)',
        width: FIXED_APP_SURFACE_WIDTH,
        height: `calc(${BOTTOM_NAV_HEIGHT}px + ${BOTTOM_SAFE_AREA})`,
        zIndex: 20,
        display: 'flex',
        justifyContent: 'space-between',
        // Bottom-aligned so the taller active square protrudes upward.
        alignItems: 'flex-end',
        px: space[4],
        // `space[3]` is already a px string ('12px') — do not append another
        // unit here. The earlier `${space[3]}px` produced the invalid length
        // "12pxpx", which made the whole calc() invalid and dropped this
        // padding-bottom entirely, leaving tab content flush against the
        // bar's bottom edge (and, once viewport-fit=cover let
        // env(safe-area-inset-bottom) resolve on iOS, flush against the home
        // indicator).
        pb: `calc(${space[3]} + ${BOTTOM_SAFE_AREA})`,
        backgroundColor: tokens.neutral3,
        borderStartStartRadius: `${tokens.radius}px`,
        borderStartEndRadius: `${tokens.radius}px`,
        // The active square overhangs the top edge by design.
        overflow: 'visible',
      }}
    >
      {TABS.map((tab) => {
        const isActive = !subtle && active === tab.key
        // Leaving the web app entirely, so this one is an anchor, not a route.
        const nativeLink = hasNativeBlocker && tab.key === 'focus'
        return (
          <Box
            key={tab.key}
            {...(nativeLink
              ? { component: 'a', href: APP_BLOCKER_URL }
              : { component: NavLink, to: tab.href })}
            // The parent route already knows which tab is active, so drive
            // aria-current from that rather than NavLink's own path matching —
            // nested routes (e.g. /app/progress under the profile tab) stay
            // correctly highlighted.
            aria-current={isActive ? 'page' : undefined}
            sx={{
              // Fixed 56px per item, as in the design, rather than an even
              // 5-column split — that is what keeps the labels centred under
              // their icons at every column width.
              width: 56,
              flexShrink: 0,
              display: 'flex',
              flexDirection: 'column',
              gap: space[1],
              alignItems: 'center',
              justifyContent: 'flex-end',
              // Lift the active square a bit further above the bar than the
              // baseline overhang (see the square's own comment below) — set
              // on this link/flex-item itself, not the square, so the
              // focus-visible outline stays tight around the visible icon
              // instead of enclosing dead space beneath it.
              mb: isActive ? space[1] : undefined,
              // Vazirmatn Regular 11/1.6 in Nutral/7 — the design's own values.
              fontSize: 11,
              fontWeight: 400,
              lineHeight: 1.6,
              color: tokens.neutral7,
              textAlign: 'center',
              whiteSpace: 'nowrap',
              cursor: 'pointer',
              textDecoration: 'none',
              '&:focus-visible': {
                outline: `2px solid ${tokens.primary2}`,
                outlineOffset: 2,
                borderRadius: `${tokens.radiusLg}px`,
              },
            }}
          >
            {isActive ? (
              // 56x56 Primery/2 square with a 4px Nutral/2 ring, icon only. The
              // ring plus the overhang is what makes it read as lifted out of
              // the bar rather than highlighted inside it.
              <Box
                sx={{
                  width: 56,
                  height: 56,
                  boxSizing: 'border-box',
                  p: space[2],
                  border: `4px solid ${tokens.neutral2}`,
                  borderRadius: `${tokens.radiusLg}px`,
                  backgroundColor: tokens.primary2,
                  color: tokens.accentOn,
                  display: 'grid',
                  placeItems: 'center',
                }}
              >
                <NavIcon name={tab.icon} active />
              </Box>
            ) : (
              <>
                <NavIcon name={tab.icon} />
                <span>{tab.label}</span>
              </>
            )}
          </Box>
        )
      })}
    </Box>
  )
}
