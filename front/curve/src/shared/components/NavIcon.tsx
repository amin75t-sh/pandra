export type NavIconName = 'home' | 'roadmap' | 'focus' | 'chat' | 'profile'

interface NavIconProps {
  name: NavIconName
  active?: boolean
}

const lineProps = {
  fill: 'none',
  stroke: 'currentColor',
  strokeWidth: 1.5,
  strokeLinecap: 'round' as const,
  strokeLinejoin: 'round' as const,
}

/** Figma navigation glyphs as theme-aware vectors. */
export function NavIcon({ name }: NavIconProps) {
  if (name === 'chat') {
    return (
      <svg aria-hidden="true" width="24" height="24" viewBox="0 0 24 24" {...lineProps}>
        <path d="M20.5 11.5a8.5 8.5 0 0 1-12.34 7.56L3 20.5l1.48-5.08A8.5 8.5 0 1 1 20.5 11.5Z" />
        <path d="M8.5 11.5h.01M12 11.5h.01M15.5 11.5h.01" strokeWidth="2" />
      </svg>
    )
  }

  if (name === 'focus') {
    return (
      <svg aria-hidden="true" width="24" height="24" viewBox="0 0 24 24" {...lineProps}>
        <path d="M11.081 13.152 8 7l5.42 4.28a1.52 1.52 0 0 1 .008 2.38 1.52 1.52 0 0 1-2.347-.508Z" />
        <path d="M5 4.82A10 10 0 1 0 13.987 2.153c-.836-.169-1.254-.253-1.62.047C12 2.501 12 2.987 12 3.96v1.002" />
      </svg>
    )
  }

  if (name === 'roadmap') {
    return (
      <svg aria-hidden="true" width="24" height="24" viewBox="0 0 24 24" {...lineProps}>
        <circle cx="5.03" cy="18.967" r="3" />
        <path d="M11.53 6.967h-2c-1.934 0-3.5 1.343-3.5 3s1.566 3 3.5 3h3c1.932 0 3.5 1.343 3.5 3s-1.568 3-3.5 3h-1.5" />
        <path d="M18.28 2.033c-2.072 0-3.75 1.628-3.75 3.637 0 1.148.468 2.04 1.406 2.838.66.562 1.863 1.768 2.344 2.525.504-.742 1.682-1.963 2.343-2.525.937-.797 1.406-1.69 1.406-2.838 0-2.009-1.68-3.637-3.75-3.637Z" />
        <circle cx="18.29" cy="5.533" r=".25" />
      </svg>
    )
  }

  if (name === 'home') {
    return (
      <svg aria-hidden="true" width="24" height="24" viewBox="0 0 24 24" {...lineProps}>
        <path d="M1.25 10.75 10.358 3.56a1.44 1.44 0 0 1 1.784 0l3.608 2.848V4.75a1 1 0 0 1 1-1h1a1 1 0 0 1 1 1v4.026l2.5 1.974" />
        <path d="M20.75 12.25v4c0 2.828 0 4.243-.879 5.121-.878.879-2.293.879-5.121.879h-4c-2.828 0-4.243 0-5.121-.879-.879-.878-.879-2.293-.879-5.121v-4" />
        <path d="M15.75 19.25c-.8.622-1.85 1-3 1s-2.2-.378-3-1" />
      </svg>
    )
  }

  return (
    <svg aria-hidden="true" width="24" height="24" viewBox="0 0 24 24" {...lineProps}>
      <circle cx="12" cy="11.25" r="3.5" />
      <circle cx="12" cy="12" r="10" />
      <path d="M18 20c0-3.314-2.686-6-6-6s-6 2.686-6 6" />
    </svg>
  )
}
