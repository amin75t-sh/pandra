import { useCallback, useEffect, useMemo, useState } from 'react'
import { Box, Typography } from '@mui/material'
import { useNavigate } from 'react-router-dom'
import { tokens } from '../../theme/tokens'
import { AppHeader } from '../../shared/components/AppHeader'
import { AppIcon } from '../../shared/icons/AppIcon'
import { RobotAvatar } from '../../shared/components/RobotAvatar'
import { PrimaryButton } from '../../shared/components/Buttons'
import { toFa } from '../../utils/faDigits'
import { listRoadmaps } from '../../shared/api/roadmapApi'
import type { RoadmapListItem } from '../../shared/api/roadmapApi'
import { mapListItemToCard } from '../../shared/api/roadmapMappers'
import { listSessions } from '../../shared/api/adaptiveLearningApi'
import { sessionsToLibraryCards } from '../../shared/api/adaptiveLearningMappers'
import type { SessionCardData } from '../../shared/api/adaptiveLearningMappers'
import { errorMessage } from '../../shared/api/client'
import { useDocumentTitle } from '../../shared/hooks/useDocumentTitle'
import { FilterTabs } from './components/FilterTabs'
import type { FilterValue } from './components/FilterTabs'
import { RoadmapCard } from './components/RoadmapCard'
import { AdaptiveSessionCard } from './components/AdaptiveSessionCard'

/** Roadmap library — the current user's AI-generated roadmaps from the backend. */
export function RoadmapPage() {
  const nav = useNavigate()
  const [filter, setFilter] = useState<FilterValue>('all')
  const [items, setItems] = useState<RoadmapListItem[] | null>(null)
  const [sessions, setSessions] = useState<SessionCardData[]>([])
  const [error, setError] = useState<string | null>(null)

  useDocumentTitle('نقشه‌های راه')

  // AdaptiveLearning sessions come from a separate module (see
  // sessionsToLibraryCards) — a failure here (feature off, or a transient
  // error on a background poll) just leaves whatever was already shown; it
  // never blocks or blanks the main roadmap list.
  const loadSessions = useCallback(async () => {
    try {
      setSessions(sessionsToLibraryCards(await listSessions()))
    } catch {
      /* leave prior state */
    }
  }, [])

  const load = useCallback(async () => {
    setError(null)
    setItems(null)
    const sessionsLoad = loadSessions()
    try {
      setItems(await listRoadmaps())
    } catch (e: unknown) {
      setError(errorMessage(e, 'بارگذاری نقشه‌ها ناموفق بود.'))
    }
    await sessionsLoad
  }, [loadSessions])

  useEffect(() => {
    void load()
  }, [load])

  // A card doesn't otherwise learn that its job finished (or failed) unless
  // the user reloads — poll while at least one session is still generating,
  // so "در حال ساخته شدن…" turns into "آماده است" (or a failure) on its own.
  useEffect(() => {
    if (!sessions.some((s) => s.cardStatus === 'generating')) return
    const id = setInterval(() => void loadSessions(), 5000)
    return () => clearInterval(id)
  }, [sessions, loadSessions])

  // Drop the row locally instead of refetching: the delete already succeeded,
  // and a reload would blank the whole list behind a spinner.
  const handleDeleted = useCallback((roadmapId: string) => {
    setItems((prev) => (prev ?? []).filter((r) => r.roadmap_id !== roadmapId))
  }, [])

  const cards = useMemo(() => (items ?? []).map(mapListItemToCard), [items])
  const visible = useMemo(
    () => (filter === 'all' ? cards : cards.filter((r) => r.state === filter)),
    [cards, filter],
  )

  return (
    <Box className="ta-stagger">
      <AppHeader
        title="نقشه‌های راه"
        subtitle={items ? `${toFa(items.length + sessions.length)} نقشه` : 'کتابخانهٔ مسیرهای یادگیری'}
        actionIcon="plus"
        actionLabel="ساخت نقشهٔ جدید"
        onAction={() => nav('/app/learn/new')}
      />

      {/* Generate-new CTA */}
      <Box
        component="button"
        type="button"
        onClick={() => nav('/app/learn/new')}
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
          border: `1px dashed ${tokens.primaryLow}`,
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
          <Typography component="small" sx={{ color: tokens.muted, fontSize: 11 }}>
            اسم درس یا فصل کتاب را بنویس تا مسیرش را بسازم
          </Typography>
        </Box>
        <Box
          aria-hidden="true"
          sx={{ width: 26, height: 26, display: 'grid', placeItems: 'center', borderRadius: '50%', backgroundColor: tokens.tealDark, color: tokens.surface }}
        >
          <AppIcon name="plus" sx={{ '& svg': { width: 14, height: 14 } }} />
        </Box>
      </Box>

      {/* Sessions still being built or waiting to start — a separate module
          from the roadmaps below (see sessionsToLibraryCards), always shown
          regardless of the filter so a just-created one is never invisible. */}
      {sessions.length > 0 && (
        <Box className="ta-lib-list" sx={{ display: 'grid', gap: '10px', mb: '16px' }}>
          {sessions.map((s) => (
            <AdaptiveSessionCard key={s.id} session={s} />
          ))}
        </Box>
      )}

      <FilterTabs value={filter} onChange={setFilter} />

      {/* Loading */}
      {items === null && !error && (
        <Typography sx={{ textAlign: 'center', color: tokens.muted, fontSize: 12, mt: '32px' }}>
          در حال بارگذاری نقشه‌ها…
        </Typography>
      )}

      {/* Error / unauthorized + retry */}
      {error && (
        <Box sx={{ textAlign: 'center', mt: '28px' }}>
          <Typography sx={{ color: tokens.muted, fontSize: 13, mb: '12px' }}>{error}</Typography>
          <PrimaryButton onClick={() => void load()}>تلاش دوباره</PrimaryButton>
        </Box>
      )}

      {/* Empty */}
      {items !== null && !error && visible.length === 0 && sessions.length === 0 && (
        <Box sx={{ textAlign: 'center', mt: '36px', color: tokens.muted }}>
          <Box sx={{ mb: '10px' }}>
            <AppIcon name="map" sx={{ color: tokens.teal, '& svg': { width: 38, height: 38 } }} />
          </Box>
          <Typography sx={{ fontSize: 13, lineHeight: 1.9, maxWidth: 260, mx: 'auto' }}>
            هنوز نقشه‌ای نساخته‌ای. با دکمهٔ «نقشهٔ راه جدید بساز» اولین مسیرت را بساز.
          </Typography>
        </Box>
      )}

      {/* List */}
      {items !== null && !error && visible.length > 0 && (
        <Box className="ta-lib-list" sx={{ display: 'grid', gap: '10px' }}>
          {visible.map((r) => (
            <RoadmapCard key={r.id} roadmap={r} onDeleted={handleDeleted} />
          ))}
        </Box>
      )}

    </Box>
  )
}
