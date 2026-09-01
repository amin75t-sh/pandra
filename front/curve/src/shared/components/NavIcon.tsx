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
        {/* Rebuilt from the original Figma-exported vectors (see
            src/assets/nav-home-{a,b,c}.svg — roof-with-chimney, walls, door)
            instead of the hand-rewritten path that shipped in this file:
            that version had mismatched coordinates that left the roof
            visibly floating above the walls with a gap. Each source path is
            still centred in its own local box, so they're composed here by
            offsetting roof/walls/door relative to each other (a 2-unit roof
            overhang past the walls on each side, eaves level with the
            walls' own top edge, door centred over the walls near the
            bottom), then the whole assembly is translated once to centre it
            in the 24x24 frame. */}
        <g transform="translate(-0.7, 2.05)">
          <path d="M2.750031 8.75 L11.85763 1.55982 C12.1117 1.35915 12.4261 1.25 12.75 1.25 C13.0739 1.25 13.3883 1.35915 13.6424 1.55982 L17.25 4.40789 V2.75 C17.25 2.19772 17.6977 1.75 18.25 1.75 H19.25 C19.8023 1.75 20.25 2.19771 20.25 2.75 V6.77632 L22.75 8.75" />
          <path d="M20.75 8.75 V12.75 C20.75 15.5784 20.75 16.9926 19.8713 17.8713 C18.9926 18.75 17.5784 18.75 14.75 18.75 H10.75 C7.92157 18.75 6.50736 18.75 5.62868 17.8713 C4.750001 16.9926 4.750001 15.5784 4.750001 12.75 V8.75" />
          <path d="M15.75003 16.750034 C14.95053 17.37243 13.90023 17.75003 12.75003 17.75003 C11.59983 17.75003 10.54955 17.37243 9.750034 16.750034" />
        </g>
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
