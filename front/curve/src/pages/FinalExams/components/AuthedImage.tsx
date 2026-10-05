import { useEffect, useState } from 'react'
import { Box, Typography } from '@mui/material'
import { fetchFigureBlobUrl } from '../../../shared/api/finalExamApi'
import { tokens } from '../../../theme/tokens'

/** A question figure. Fetched with the bearer token (plain <img src> cannot send it). */
export function AuthedImage({ path, alt }: { path: string; alt: string }) {
  const [url, setUrl] = useState<string | null>(null)
  const [failed, setFailed] = useState(false)
  useEffect(() => {
    let alive = true
    let made: string | null = null
    fetchFigureBlobUrl(path)
      .then((u) => { made = u; if (alive) setUrl(u); else URL.revokeObjectURL(u) })
      .catch(() => { if (alive) setFailed(true) })
    return () => { alive = false; if (made) URL.revokeObjectURL(made) }
  }, [path])
  if (failed) return <Typography sx={{ fontSize: 12, color: tokens.muted }}>تصویر بارگذاری نشد.</Typography>
  if (!url) return <Box sx={{ height: 120, borderRadius: '8px', backgroundColor: tokens.surfaceSunk }} />
  return <Box component="img" src={url} alt={alt} sx={{ maxWidth: '100%', borderRadius: '8px', border: `1px solid ${tokens.border}`, backgroundColor: '#fff' }} />
}
