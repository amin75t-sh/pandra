import { Box, Typography } from '@mui/material'
import { Card } from '../../../shared/components/Card'
import { AppIcon } from '../../../shared/icons/AppIcon'
import { useColorScheme } from '../../../theme/colorScheme'
import type { SchemeSetting } from '../../../theme/colorScheme'
import { iconSize, tokens } from '../../../theme/tokens'

const SCHEME_STEPS: SchemeSetting[] = ['system', 'light', 'dark']

const SCHEME_LABEL: Record<SchemeSetting, string> = {
  system: 'خودکار',
  light: 'روشن',
  dark: 'تاریک',
}

/** Device-local appearance control; it stays available even if account settings fail. */
export function ThemeSettingButton() {
  const scheme = useColorScheme()
  const currentLabel = SCHEME_LABEL[scheme.setting]

  function cycleScheme() {
    const currentIndex = SCHEME_STEPS.indexOf(scheme.setting)
    scheme.setSetting(SCHEME_STEPS[(currentIndex + 1) % SCHEME_STEPS.length])
  }

  return (
    <Card p={0} sx={{ mb: '16px', overflow: 'hidden', borderRadius: '12px' }}>
      <Box
        component="button"
        type="button"
        onClick={cycleScheme}
        aria-label={`تغییر تم، حالت فعلی ${currentLabel}`}
        sx={{
          width: '100%',
          minHeight: 58,
          p: '13px 14px',
          display: 'grid',
          gridTemplateColumns: '20px 1fr auto',
          alignItems: 'center',
          gap: '10px',
          border: 0,
          bgcolor: 'transparent',
          color: tokens.fg,
          fontFamily: 'inherit',
          textAlign: 'start',
          cursor: 'pointer',
          '&:active': { bgcolor: tokens.aquaPale },
          '&:focus-visible': { outline: `2px solid ${tokens.primary2}`, outlineOffset: -2 },
        }}
      >
        <AppIcon name="theme" sx={{ color: tokens.primary1, '& svg': { width: iconSize.sm, height: iconSize.sm } }} />
        <Box>
          <Typography component="strong" sx={{ display: 'block', fontSize: 13, fontWeight: 700 }}>
            تغییر تم
          </Typography>
          <Typography component="span" sx={{ color: tokens.faint, fontSize: 10.5 }}>
            روشن، تاریک یا هماهنگ با گوشی
          </Typography>
        </Box>
        <Typography component="span" sx={{ color: tokens.primary1, fontSize: 11, fontWeight: 700 }}>
          {currentLabel}
        </Typography>
      </Box>
    </Card>
  )
}
