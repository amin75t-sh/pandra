import { useCallback } from 'react'
import { Box, CircularProgress, Typography } from '@mui/material'
import { useNavigate } from 'react-router-dom'
import { BackHeader } from '../../shared/components/AppHeader'
import { Card } from '../../shared/components/Card'
import { ErrorState } from '../../shared/components/ErrorState'
import { useToast } from '../../shared/components/Toast'
import { useAsync } from '../../shared/hooks/useAsync'
import { useDocumentTitle } from '../../shared/hooks/useDocumentTitle'
import { getReferral } from '../../shared/api/referralApi'
import { referralShareText, referralStatusLabel } from '../../shared/referral/referral'
import { toFa } from '../../utils/faDigits'
import { tokens } from '../../theme/tokens'

const STEPS = [
  'لینک یا کدت رو برای دوستت بفرست.',
  'دوستت ثبت‌نام می‌کنه و درس می‌خونه تا به سطح ۲ برسه. هر دوتون ۳۰ بامبو می‌گیرین.',
  'اگه اشتراک بخره، ۵۰ بامبوی دیگه برای توئه.',
]

const primaryBtn = {
  height: 40,
  border: 0,
  borderRadius: '12px',
  bgcolor: tokens.tealDark,
  color: tokens.accentOn,
  fontFamily: 'inherit',
  fontSize: 13,
  fontWeight: 800,
  cursor: 'pointer',
  '&:focus-visible': { outline: `2px solid ${tokens.teal}`, outlineOffset: 2 },
} as const

const ghostBtn = {
  ...primaryBtn,
  border: `1px solid ${tokens.accent}`,
  bgcolor: 'transparent',
  color: tokens.accent,
} as const

export function InvitePage() {
  const nav = useNavigate()
  const toast = useToast()
  useDocumentTitle('دعوت دوستان')
  const res = useAsync(useCallback(() => getReferral(), []), {
    fallbackMessage: 'دریافت اطلاعات دعوت ناموفق بود.',
  })

  const copy = async (text: string, done: string) => {
    try {
      await navigator.clipboard.writeText(text)
      toast.show(done)
    } catch {
      toast.show('کپی نشد. دستی کپی کن.')
    }
  }

  const share = async (link: string) => {
    if (typeof navigator.share === 'function') {
      try {
        await navigator.share({ text: referralShareText(link) })
        return
      } catch (e) {
        // The user closing the sheet is not a failure; anything else falls back to copy.
        if (e instanceof DOMException && e.name === 'AbortError') return
      }
    }
    await copy(referralShareText(link), 'لینک کپی شد')
  }

  return (
    <Box className="ta-invite-page">
      <BackHeader title="دعوت دوستان" onBack={() => nav('/app/profile')} />

      {res.error ? (
        <ErrorState message={res.error} onRetry={() => void res.reload()} />
      ) : res.data ? (
        <Box sx={{ display: 'grid', gap: '12px' }}>
          <Card p="14px" sx={{ display: 'grid', gap: '10px' }}>
            {STEPS.map((text, i) => (
              <Box key={text} sx={{ display: 'flex', gap: '8px', alignItems: 'flex-start' }}>
                <Box
                  component="span"
                  sx={{
                    flex: 'none',
                    width: 22,
                    height: 22,
                    borderRadius: '50%',
                    display: 'grid',
                    placeItems: 'center',
                    bgcolor: tokens.accent,
                    color: tokens.accentOn,
                    fontSize: 12,
                  }}
                >
                  {toFa(i + 1)}
                </Box>
                <Typography sx={{ m: 0, fontSize: 12.5, lineHeight: 1.9, color: tokens.fg }}>{text}</Typography>
              </Box>
            ))}
          </Card>

          <Card p="14px" sx={{ display: 'grid', gap: '8px' }}>
            <Typography sx={{ m: 0, fontSize: 12.5, color: tokens.muted }}>کد دعوت تو</Typography>
            <Box
              dir="ltr"
              sx={{
                p: '8px',
                borderRadius: '10px',
                border: `1px dashed ${tokens.accent}`,
                bgcolor: tokens.aquaSoft,
                color: tokens.accent,
                fontFamily: 'ui-monospace, Menlo, monospace',
                fontSize: 22,
                fontWeight: 700,
                letterSpacing: '4px',
                textAlign: 'center',
                userSelect: 'all',
              }}
            >
              {res.data.code}
            </Box>
            <Box component="button" type="button" onClick={() => void share(res.data!.link)} sx={primaryBtn}>
              فرستادن لینک دعوت
            </Box>
            <Box component="button" type="button" onClick={() => void copy(res.data!.code, 'کد کپی شد')} sx={ghostBtn}>
              کپی کد
            </Box>
          </Card>

          <Box sx={{ display: 'grid', gridTemplateColumns: 'repeat(3, minmax(0, 1fr))', gap: '6px' }}>
            {[
              { label: 'دعوت‌شده', value: res.data.invited },
              { label: 'فعال شدن', value: res.data.activated },
              { label: 'بامبو گرفتی', value: res.data.bamboo_earned },
            ].map((stat) => (
              <Card key={stat.label} p="8px" sx={{ textAlign: 'center' }}>
                <Typography component="strong" sx={{ display: 'block', fontSize: 16, lineHeight: 1.6, color: tokens.fg }}>
                  {toFa(stat.value)}
                </Typography>
                <Typography component="span" sx={{ display: 'block', fontSize: 10.5, color: tokens.muted }}>
                  {stat.label}
                </Typography>
              </Card>
            ))}
          </Box>

          <Card p="14px">
            {res.data.invitees.map((inv, i) => (
              <Box
                key={`${inv.label}-${inv.created_at}-${i}`}
                sx={{
                  display: 'flex',
                  justifyContent: 'space-between',
                  gap: '8px',
                  py: '6px',
                  borderBottom: `1px solid ${tokens.neutral3}`,
                  fontSize: 12.5,
                }}
              >
                <Box component="span" sx={{ color: tokens.fg, minWidth: 0, overflowWrap: 'anywhere' }}>{toFa(inv.label)}</Box>
                <Box
                  component="span"
                  sx={{
                    flex: 'none',
                    fontWeight: inv.status === 'pending' ? 400 : 700,
                    color: inv.status === 'pending' ? tokens.faint : tokens.accent,
                  }}
                >
                  {referralStatusLabel(inv.status, inv.bamboo)}
                </Box>
              </Box>
            ))}
            <Typography sx={{ m: 0, mt: '6px', fontSize: 11, color: tokens.muted }}>
              هر ماه جایزهٔ فعال‌شدن تا {toFa(res.data.monthly_cap)} دوست حساب می‌شه.
            </Typography>
          </Card>
        </Box>
      ) : (
        <Box sx={{ display: 'grid', placeItems: 'center', p: 4 }}><CircularProgress size={24} /></Box>
      )}
    </Box>
  )
}
