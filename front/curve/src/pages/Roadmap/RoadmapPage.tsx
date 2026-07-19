import { useMemo, useState } from 'react'
import { Box, Typography } from '@mui/material'
import { useNavigate } from 'react-router-dom'
import { tokens } from '../../theme/tokens'
import { AppHeader } from '../../shared/components/AppHeader'
import { AppIcon } from '../../shared/icons/AppIcon'
import { RobotAvatar } from '../../shared/components/RobotAvatar'
import { useToast } from '../../shared/components/Toast'
import { toFa } from '../../utils/faDigits'
import { roadmaps } from '../../shared/data/mockData'
import { FilterTabs } from './components/FilterTabs'
import type { FilterValue } from './components/FilterTabs'
import { RoadmapCard } from './components/RoadmapCard'

/** Roadmap library — AI-generated roadmaps grouped by filter tabs. */
export function RoadmapPage() {
  const nav = useNavigate()
  const toast = useToast()
  const [filter, setFilter] = useState<FilterValue>('all')

  const visible = useMemo(() => {
    if (filter === 'all') return roadmaps
    return roadmaps.filter((r) => r.state === filter)
  }, [filter])

  function onChange(v: FilterValue) {
    setFilter(v)
    const count = v === 'all' ? roadmaps.length : roadmaps.filter((r) => r.state === v).length
    toast.show(`${toFa(count)} نقشه`)
  }

  return (
    <Box className="ta-stagger">
      <AppHeader
        title="نقشه‌های راه"
        subtitle={`${toFa(roadmaps.length)} نقشه از ${toFa(4)} کتاب`}
        actionIcon="plus"
        actionLabel="ساخت نقشهٔ جدید"
        onAction={() => nav('/app/tutor')}
      />

      {/* Generate-new CTA */}
      <Box
        component="button"
        type="button"
        onClick={() => nav('/app/tutor')}
        className="ta-lib-generate"
        sx={{
          width: '100%',
          p: '12px',
          mb: '16px',
          display: 'grid',
          gridTemplateColumns: '44px 1fr auto',
          gap: '10px',
          alignItems: 'center',
          textAlign: 'start',
          cursor: 'pointer',
          border: '1px dashed rgba(15,118,110,0.45)',
          borderRadius: '18px',
          backgroundColor: tokens.aquaPale,
          boxShadow: 'none',
          color: 'inherit',
        }}
      >
        <RobotAvatar size={44} radius={13} />
        <Box>
          <Typography component="strong" sx={{ display: 'block', fontSize: 13 }}>
            نقشهٔ راه جدید بساز
          </Typography>
          <Typography component="small" sx={{ color: tokens.muted, fontSize: 10 }}>
            اسم درس یا فصل کتاب را در گفتگو بگو تا مسیرش را بساز
          </Typography>
        </Box>
        <Box
          aria-hidden="true"
          sx={{
            width: 26,
            height: 26,
            display: 'grid',
            placeItems: 'center',
            borderRadius: '50%',
            backgroundColor: '#0b5f59',
            color: '#ffffff',
          }}
        >
          <AppIcon name="plus" sx={{ '& svg': { width: 14, height: 14 } }} />
        </Box>
      </Box>

      <FilterTabs value={filter} onChange={onChange} />

      <Box className="ta-lib-list" sx={{ display: 'grid', gap: '10px' }}>
        {visible.map((r) => (
          <RoadmapCard key={r.id} roadmap={r} />
        ))}
      </Box>
    </Box>
  )
}
