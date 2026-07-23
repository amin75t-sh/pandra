import { useCallback, useEffect, useMemo, useState } from 'react'
import { Box, Typography } from '@mui/material'
import { useNavigate } from 'react-router-dom'
import { tokens } from '../../theme/tokens'
import { AppHeader } from '../../shared/components/AppHeader'
import { AppIcon } from '../../shared/icons/AppIcon'
import { RobotAvatar } from '../../shared/components/RobotAvatar'
import { PrimaryButton } from '../../shared/components/Buttons'
import { useToast } from '../../shared/components/Toast'
import { toFa } from '../../utils/faDigits'
import { listRoadmaps, generateRoadmapStructure } from '../../shared/api/roadmapApi'
import type { RoadmapListItem } from '../../shared/api/roadmapApi'
import { mapListItemToCard } from '../../shared/api/roadmapMappers'
import { ApiError } from '../../shared/api/client'
import { FilterTabs } from './components/FilterTabs'
import type { FilterValue } from './components/FilterTabs'
import { RoadmapCard } from './components/RoadmapCard'

/** Roadmap library — the current user's AI-generated roadmaps from the backend. */
export function RoadmapPage() {
  const nav = useNavigate()
  const toast = useToast()
  const [filter, setFilter] = useState<FilterValue>('all')
  const [items, setItems] = useState<RoadmapListItem[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [creating, setCreating] = useState(false)
  const [showCreate, setShowCreate] = useState(false)
  const [topic, setTopic] = useState('')

  const load = useCallback(async () => {
    setError(null)
    setItems(null)
    try {
      setItems(await listRoadmaps())
    } catch (e: unknown) {
      setError(e instanceof ApiError ? e.message : 'بارگذاری نقشه‌ها ناموفق بود.')
    }
  }, [])

  useEffect(() => {
    void load()
  }, [load])

  const cards = useMemo(() => (items ?? []).map(mapListItemToCard), [items])
  const visible = useMemo(
    () => (filter === 'all' ? cards : cards.filter((r) => r.state === filter)),
    [cards, filter],
  )

  const createRoadmap = useCallback(async () => {
    const clean = topic.trim()
    if (!clean || creating) return
    setCreating(true)
    try {
      const structure = await generateRoadmapStructure({ user_request: clean })
      setShowCreate(false)
      setTopic('')
      nav(`/app/roadmap/${structure.roadmap_id}`)
    } catch (e: unknown) {
      toast.show(e instanceof ApiError ? e.message : 'ساخت نقشه ناموفق بود.')
    } finally {
      setCreating(false)
    }
  }, [topic, creating, nav, toast])

  return (
    <Box className="ta-stagger">
      <AppHeader
        title="نقشه‌های راه"
        subtitle={items ? `${toFa(items.length)} نقشه` : 'کتابخانهٔ مسیرهای یادگیری'}
        actionIcon="plus"
        actionLabel="ساخت نقشهٔ جدید"
        onAction={() => setShowCreate(true)}
      />

      {/* Generate-new CTA */}
      <Box
        component="button"
        type="button"
        onClick={() => setShowCreate(true)}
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
            اسم درس یا فصل کتاب را بنویس تا مسیرش را بسازم
          </Typography>
        </Box>
        <Box
          aria-hidden="true"
          sx={{ width: 26, height: 26, display: 'grid', placeItems: 'center', borderRadius: '50%', backgroundColor: '#0b5f59', color: '#ffffff' }}
        >
          <AppIcon name="plus" sx={{ '& svg': { width: 14, height: 14 } }} />
        </Box>
      </Box>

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
      {items !== null && !error && visible.length === 0 && (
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
            <RoadmapCard key={r.id} roadmap={r} />
          ))}
        </Box>
      )}

      {/* Create dialog */}
      {showCreate && (
        <Box
          role="dialog"
          aria-modal="true"
          aria-label="ساخت نقشهٔ راه"
          onClick={() => !creating && setShowCreate(false)}
          sx={{
            position: 'fixed',
            inset: 0,
            zIndex: 40,
            display: 'grid',
            placeItems: 'center',
            p: '18px',
            backgroundColor: 'rgba(16,42,42,0.45)',
            backdropFilter: 'blur(3px)',
          }}
        >
          <Box
            component="form"
            onClick={(e) => e.stopPropagation()}
            onSubmit={(e) => {
              e.preventDefault()
              void createRoadmap()
            }}
            sx={{ width: 'min(100%, 380px)', p: '18px', borderRadius: '20px', backgroundColor: '#ffffff', border: `1px solid ${tokens.border}`, display: 'grid', gap: '12px' }}
          >
            <Typography component="h2" sx={{ m: 0, fontSize: 16, fontWeight: 800 }}>
              نقشهٔ راه جدید
            </Typography>
            <Typography sx={{ m: 0, color: tokens.muted, fontSize: 12 }}>
              چه چیزی می‌خواهی یاد بگیری؟ مثلاً «فصل استوکیومتری شیمی» یا «مثلثات یازدهم».
            </Typography>
            <Box
              component="input"
              autoFocus
              aria-label="موضوع نقشه"
              placeholder="موضوع یا فصل درسی…"
              value={topic}
              disabled={creating}
              onChange={(e) => setTopic((e.target as HTMLInputElement).value)}
              sx={{
                height: 48,
                border: `1px solid ${tokens.border}`,
                borderRadius: '14px',
                px: '14px',
                fontFamily: 'inherit',
                fontSize: 14,
                color: tokens.fg,
                outline: 'none',
                backgroundColor: '#ffffff',
              }}
            />
            <Box sx={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '8px' }}>
              <Box
                component="button"
                type="button"
                disabled={creating}
                onClick={() => setShowCreate(false)}
                sx={{ height: 46, borderRadius: '14px', border: `1px solid ${tokens.border}`, backgroundColor: '#ffffff', color: tokens.muted, fontWeight: 700, fontFamily: 'inherit', fontSize: 13, cursor: 'pointer' }}
              >
                انصراف
              </Box>
              <Box
                component="button"
                type="submit"
                disabled={creating || !topic.trim()}
                sx={{
                  height: 46,
                  borderRadius: '14px',
                  border: 0,
                  backgroundColor: '#0f766e',
                  color: '#ffffff',
                  fontWeight: 800,
                  fontFamily: 'inherit',
                  fontSize: 13,
                  cursor: creating || !topic.trim() ? 'not-allowed' : 'pointer',
                  opacity: creating || !topic.trim() ? 0.6 : 1,
                }}
              >
                {creating ? 'در حال ساخت…' : 'بساز'}
              </Box>
            </Box>
          </Box>
        </Box>
      )}
    </Box>
  )
}
