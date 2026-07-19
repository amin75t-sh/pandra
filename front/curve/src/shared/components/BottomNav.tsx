import { Box } from '@mui/material'
import { useLocation, useNavigate } from 'react-router-dom'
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
  /** The AI tab keeps its label in English per the design ("AI Teacher"). */
  ai?: boolean
}

const TABS: Tab[] = [
  { key: 'home', label: 'خانه', icon: 'home', href: '/app/home' },
  { key: 'roadmap', label: 'نقشه راه', icon: 'map', href: '/app/roadmap' },
  { key: 'tutor', label: 'AI Teacher', icon: 'robot', href: '/app/tutor', ai: true },
  { key: 'focus', label: 'تمرکز', icon: 'focus', href: '/app/focus' },
  { key: 'profile', label: 'پروفایل', icon: 'profile', href: '/app/profile' },
]

/**
 * Fixed 5-tab navigation — deep-teal bar pinned to the bottom of the device
 * column. Router-aware: clicking navigates, the active tab is bolded. The
 * `subtle` variant (quiz) shows the bar without a highlighted tab.
 */
export function BottomNav({ active, subtle }: BottomNavProps) {
  const nav = useNavigate()
  const loc = useLocation()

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
        const handleClick = () => {
          if (loc.pathname !== tab.href) nav(tab.href)
        }
        return (
          <Box
            key={tab.key}
            component="a"
            onClick={handleClick}
            aria-current={isActive ? 'page' : 'false'}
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
            }}
          >
            <AppIcon name={tab.icon} sx={{ '& svg': { width: 20, height: 20 } }} />
            <span dir={tab.ai ? 'ltr' : undefined}>{tab.label}</span>
          </Box>
        )
      })}
    </Box>
  )
}
