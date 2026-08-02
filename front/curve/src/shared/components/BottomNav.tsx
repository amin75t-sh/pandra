import { Box } from '@mui/material'
import { NavLink } from 'react-router-dom'
import { cn } from '../../utils/cn'
import type { IconName } from '../icons/AppIcon'
import { AppIcon } from '../icons/AppIcon'

export type NavKey = 'home' | 'roadmap' | 'tutor' | 'focus' | 'profile'

export interface BottomNavProps {
  /** Highlight the matching tab. Omit for the subtle (non-highlighted) variant. */
  active?: NavKey
  /** `subtle` keeps the bar opaque but shows no active tab (used on /quiz). */
  subtle?: boolean
}

interface Tab {
  key: NavKey
  label: string
  icon: IconName
  href: string
}

const TABS: Tab[] = [
  { key: 'home', label: 'خانه', icon: 'home', href: '/app/home' },
  { key: 'roadmap', label: 'نقشه راه', icon: 'map', href: '/app/roadmap' },
  { key: 'tutor', label: 'همدرس', icon: 'robot', href: '/app/tutor' },
  { key: 'focus', label: 'تمرکز', icon: 'focus', href: '/app/focus' },
  { key: 'profile', label: 'پروفایل', icon: 'profile', href: '/app/profile' },
]

/**
 * Fixed 5-tab navigation — deep-teal bar pinned to the bottom of the device
 * column. Built on <NavLink>, so each tab is a real link: focusable in tab
 * order, activatable with Enter, and openable in a new tab. The `subtle`
 * variant (quiz) shows the bar without a highlighted tab.
 */
export function BottomNav({ active, subtle }: BottomNavProps) {
  return (
    <Box
      component="nav"
      className={cn('ta-bottom-nav', subtle && 'ta-bottom-nav--subtle')}
      aria-label="ناوبری اصلی"
      sx={{
        position: 'fixed',
        insetInlineStart: '50%',
        bottom: '10px',
        transform: 'translateX(-50%)',
        width: 'min(100% - 20px, 410px)',
        height: 76,
        zIndex: 20,
        display: 'grid',
        gridTemplateColumns: 'repeat(5, 1fr)',
        alignItems: 'center',
        border: '1px solid #0b5f59',
        borderRadius: '24px',
        backgroundColor: '#0b5f59',
      }}
    >
      {TABS.map((tab) => {
        const isActive = !subtle && active === tab.key
        return (
          <Box
            key={tab.key}
            component={NavLink}
            to={tab.href}
            // The parent route already knows which tab is active, so drive
            // aria-current from that rather than NavLink's own path matching —
            // nested routes (e.g. /app/progress under the profile tab) stay
            // correctly highlighted.
            aria-current={isActive ? 'page' : undefined}
            sx={{
              minWidth: 0,
              minHeight: 54,
              display: 'flex',
              flexDirection: 'column',
              gap: '3px',
              alignItems: 'center',
              justifyContent: 'center',
              fontSize: 9,
              fontWeight: isActive ? 800 : 600,
              color: isActive ? '#ffffff' : 'rgba(255,255,255,0.66)',
              cursor: 'pointer',
              textDecoration: 'none',
              borderRadius: '18px',
              // Keyboard users need to see where they are; mouse users don't get
              // a ring. `focus-visible` gives each group what it needs.
              '&:focus-visible': {
                outline: '2px solid #ffffff',
                outlineOffset: '-3px',
              },
            }}
          >
            <AppIcon name={tab.icon} sx={{ '& svg': { width: 20, height: 20 } }} />
            <span>{tab.label}</span>
          </Box>
        )
      })}
    </Box>
  )
}
