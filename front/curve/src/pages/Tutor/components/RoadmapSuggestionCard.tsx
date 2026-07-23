import { useState } from 'react'
import { Box, Typography } from '@mui/material'
import { useNavigate } from 'react-router-dom'
import { generateRoadmapStructure } from '../../../shared/api/roadmapApi'
import { useToast } from '../../../shared/components/Toast'
import { ApiError } from '../../../shared/api/client'

/** Inline CTA under an AI answer: turn the topic into a full roadmap. Shown only
 * when the backend flagged the question as roadmap-worthy. */
export function RoadmapSuggestionCard({ title }: { title: string; subject: string }) {
  const nav = useNavigate()
  const toast = useToast()
  const [busy, setBusy] = useState(false)
  const [dismissed, setDismissed] = useState(false)
  if (dismissed) return null

  async function create() {
    setBusy(true)
    try {
      const s = await generateRoadmapStructure({ user_request: title })
      nav(`/app/roadmap/${s.roadmap_id}`)
    } catch (e: unknown) {
      toast.show(e instanceof ApiError ? e.message : 'ساخت نقشهٔ راه ناموفق بود.')
      setBusy(false)
    }
  }

  return (
    <Box
      sx={{
        alignSelf: 'flex-end',
        maxWidth: '86%',
        mt: '-4px',
        p: '11px 13px',
        borderRadius: '15px',
        border: '1px dashed rgba(15,118,110,0.5)',
        backgroundColor: 'rgba(15,118,110,0.06)',
      }}
    >
      <Typography sx={{ m: 0, fontSize: 12.5, mb: '9px' }}>
        {`می‌خوای یک نقشهٔ راه کامل برای «${title}» بسازم؟`}
      </Typography>
      <Box sx={{ display: 'flex', gap: '8px' }}>
        <Box
          component="button"
          type="button"
          onClick={create}
          disabled={busy}
          sx={{
            flex: 1,
            height: 36,
            border: 0,
            borderRadius: '11px',
            color: '#fff',
            backgroundColor: '#0f766e',
            fontWeight: 700,
            fontSize: 12,
            cursor: busy ? 'wait' : 'pointer',
            opacity: busy ? 0.7 : 1,
          }}
        >
          {busy ? 'در حال ساخت…' : 'بله، بساز'}
        </Box>
        <Box
          component="button"
          type="button"
          onClick={() => setDismissed(true)}
          disabled={busy}
          sx={{
            flex: 1,
            height: 36,
            borderRadius: '11px',
            border: '1px solid rgba(15,118,110,0.3)',
            backgroundColor: '#fff',
            color: '#0f766e',
            fontWeight: 700,
            fontSize: 12,
            cursor: 'pointer',
          }}
        >
          خیر
        </Box>
      </Box>
    </Box>
  )
}
