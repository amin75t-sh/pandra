import { useEffect } from 'react'
import { Box, Typography } from '@mui/material'
import { useRouteError } from 'react-router-dom'
import { tokens } from '../theme/tokens'
import { PrimaryButton, SecondaryButton } from '../shared/components/Buttons'

/** Once per tab session: a failed chunk after a deploy reloads by itself. */
const RELOADED_KEY = 'ta.chunkReloaded'

/** A lazy route's chunk 404s when a deploy replaced it under an open tab. */
function isStaleChunk(error: unknown): boolean {
  const message = error instanceof Error ? error.message : String(error ?? '')
  return /dynamically imported module|Importing a module script failed|Failed to fetch dynamically|ChunkLoadError/i.test(message)
}

/**
 * What a crashed screen shows instead of a blank page: a plain apology and
 * two ways out. Wired as the router's `errorElement`, so a render error in
 * any page lands here with the rest of the app still usable. A stale chunk
 * after a deploy is not the learner's problem: it reloads once on its own.
 */
export function RouteError() {
  const error = useRouteError()
  const stale = isStaleChunk(error)

  useEffect(() => {
    if (!stale) return
    try {
      if (sessionStorage.getItem(RELOADED_KEY)) return
      sessionStorage.setItem(RELOADED_KEY, '1')
    } catch { /* no storage: still try the reload once */ }
    window.location.reload()
  }, [stale])

  useEffect(() => {
    console.error('route error', error)
  }, [error])

  return (
    <Box
      role="alert"
      sx={{
        minHeight: '100dvh', display: 'grid', placeItems: 'center', p: '24px',
        bgcolor: tokens.bg, textAlign: 'center',
      }}
    >
      <Box sx={{ maxWidth: 340 }}>
        <Typography component="h1" sx={{ m: 0, fontSize: 18, fontWeight: 800, color: tokens.fg }}>
          {stale ? 'نسخهٔ تازهٔ پاندرابات آمده' : 'این صفحه درست باز نشد'}
        </Typography>
        <Typography sx={{ mt: '8px', mb: '20px', fontSize: 13, color: tokens.muted, lineHeight: 1.9 }}>
          {stale
            ? 'یک بار صفحه را دوباره بارگذاری کن تا نسخهٔ جدید باز شود.'
            : 'مشکل از ما بود، نه از تو. دوباره امتحان کن یا به خانه برگرد.'}
        </Typography>
        <Box sx={{ display: 'grid', gap: '10px' }}>
          <PrimaryButton onClick={() => window.location.reload()}>بارگذاری دوباره</PrimaryButton>
          <SecondaryButton onClick={() => window.location.assign('/app/home')}>برگشت به خانه</SecondaryButton>
        </Box>
      </Box>
    </Box>
  )
}
