/** Brand mascot ("دستیار آموزشی" / Study Buddy), colored to the MUI palette. */
export function Mascot({ size = 96, glow = true }: { size?: number; glow?: boolean }) {
  const id = 'mascot-body'
  return (
    <svg width={size} height={size} viewBox="0 0 120 120" fill="none" style={{ display: 'block' }}>
      <defs>
        <linearGradient id={id} x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="#42a5f5" />
          <stop offset="1" stopColor="#1565c0" />
        </linearGradient>
      </defs>
      {glow && <circle cx="60" cy="62" r="54" fill="#1976d2" opacity="0.08" />}
      {/* antenna */}
      <line x1="60" y1="18" x2="60" y2="33" stroke="#1565c0" strokeWidth="4" strokeLinecap="round" />
      <circle cx="60" cy="15" r="7" fill="#ed6c02" />
      <path
        d="M60 9 l1.6 3.6 3.9.3 -3 2.6 .9 3.8 -3.4-2 -3.4 2 .9-3.8 -3-2.6 3.9-.3z"
        fill="#ffffff"
        opacity=".85"
      />
      {/* body */}
      <rect x="22" y="32" width="76" height="68" rx="22" fill={`url(#${id})`} />
      {/* face screen */}
      <rect x="33" y="44" width="54" height="40" rx="12" fill="#ffffff" />
      {/* eyes */}
      <circle cx="50" cy="62" r="6.5" fill="#212121" />
      <circle cx="70" cy="62" r="6.5" fill="#212121" />
      <circle cx="52" cy="60" r="2.2" fill="#ffffff" />
      <circle cx="72" cy="60" r="2.2" fill="#ffffff" />
      {/* cheeks */}
      <circle cx="41" cy="71" r="4" fill="#ba68c8" opacity=".55" />
      <circle cx="79" cy="71" r="4" fill="#ba68c8" opacity=".55" />
      {/* smile */}
      <path d="M53 73 q7 7 14 0" stroke="#212121" strokeWidth="3" strokeLinecap="round" fill="none" />
      {/* arms */}
      <circle cx="20" cy="74" r="7" fill="#1976d2" />
      <circle cx="100" cy="74" r="7" fill="#9c27b0" />
    </svg>
  )
}
