import { BookOpen, ClipboardCheck, MessagesSquare, Timer, UserRound } from 'lucide-react'
import { Link } from 'react-router-dom'
import { APP_BLOCKER_URL, useSupportsNativeBlocker } from '../hooks/useInAppHost'
import { BOTTOM_NAV_HEIGHT, BOTTOM_SAFE_AREA, FIXED_APP_SURFACE_WIDTH } from '../../theme/layout'
import s from './BottomNav.module.css'

const tabs = [
  { key: 'roadmap', label: 'درسنامه', icon: BookOpen, href: '/app/roadmap' },
  { key: 'exams', label: 'آزمون', icon: ClipboardCheck, href: '/app/exams' },
  { key: 'chat', label: 'پاندرابات', icon: MessagesSquare, href: '/app/home' },
  { key: 'focus', label: 'تمرکز', icon: Timer, href: '/app/focus' },
  { key: 'profile', label: 'پروفایل', icon: UserRound, href: '/app/profile' },
] as const
export type NavKey = (typeof tabs)[number]['key']
export interface BottomNavProps {
  active?: NavKey
  subtle?: boolean
  onRequest?: (href: string) => void
}

export function BottomNav({ active, subtle, onRequest }: BottomNavProps) {
  const hasNativeBlocker = useSupportsNativeBlocker()
  return (
    <nav
      className={'ta-bottom-nav ' + s.nav}
      aria-label="ناوبری اصلی"
      style={{
        width: FIXED_APP_SURFACE_WIDTH,
        height: 'calc(' + BOTTOM_NAV_HEIGHT + 'px + ' + BOTTOM_SAFE_AREA + ')',
        paddingBottom: BOTTOM_SAFE_AREA,
      }}
    >
      {tabs.map((tab) => {
        const nativeLink = hasNativeBlocker && tab.key === 'focus'
        const props = {
          className: tab.key === 'chat' ? s.chat : undefined,
          'aria-current': !subtle && active === tab.key ? ('page' as const) : undefined,
          children: (
            <>
              <span>
                <tab.icon size={23} strokeWidth={1.9} />
              </span>
              {tab.label}
            </>
          ),
        }
        if (onRequest && tab.key !== 'chat')
          return <button key={tab.key} {...props} onClick={() => onRequest(tab.href)} />
        if (nativeLink) return <a key={tab.key} {...{ href: APP_BLOCKER_URL }} {...props} />
        return <Link key={tab.key} to={tab.href} {...props} />
      })}
    </nav>
  )
}
