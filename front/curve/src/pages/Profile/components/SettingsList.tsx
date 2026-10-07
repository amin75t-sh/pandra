import { useCallback, useState } from 'react'
import { Box, Switch, Typography } from '@mui/material'
import { useNavigate } from 'react-router-dom'
import { tokens, iconSize } from '../../../theme/tokens'
import { Card } from '../../../shared/components/Card'
import { AppIcon } from '../../../shared/icons/AppIcon'
import type { IconName } from '../../../shared/icons/AppIcon'
import { useToast } from '../../../shared/components/Toast'
import { errorMessage } from '../../../shared/api/client'
import { updateSettings } from '../../../shared/api/accountApi'
import type { AppSettings } from '../../../shared/api/accountApi'
import { billingApi, billingChannel, isStoreChannel } from '../../../shared/api/billingApi'
import { useAsync } from '../../../shared/hooks/useAsync'
import { featureUsageLine, planExpiryLabel, TUTOR_MESSAGE_FEATURE_KEY } from '../../../shared/api/billingMappers'
import { toFa } from '../../../utils/faDigits'

const GOAL_STEPS = [30, 45, 60, 90, 120]

/**
 * Plan row — the one place in Profile that reads `GET /billing/me`, so a
 * learner sees their plan name, expiry and today's `tutor.message` standing
 * before ever walking into a 402. Fails quiet (renders nothing) on error or
 * while loading, since this is a secondary line, not the settings the rest
 * of the card exists for.
 */
function PlanRow() {
  const nav = useNavigate()
  const res = useAsync(useCallback(() => billingApi.getMe(), []), {
    fallbackMessage: 'دریافت وضعیت پلن ناموفق بود.',
  })
  if (!res.data) return null

  const { plan, features } = res.data
  const expiry = planExpiryLabel(plan.ends_at)
  const usage = featureUsageLine(
    features[TUTOR_MESSAGE_FEATURE_KEY],
    !isStoreChannel(billingChannel()),
  )

  return (
    <Box
      component="button"
      type="button"
      onClick={() => nav('/app/plans')}
      sx={{
        display: 'grid',
        gridTemplateColumns: '18px 1fr',
        gap: '10px',
        alignItems: 'center',
        width: '100%',
        p: '13px 14px',
        border: 0,
        borderBottom: `1px solid ${tokens.border}`,
        backgroundColor: 'transparent',
        cursor: 'pointer',
        textAlign: 'start',
        color: 'inherit',
        fontFamily: 'inherit',
        '&:active': { backgroundColor: tokens.aquaPale },
        '&:focus-visible': { outline: `2px solid ${tokens.teal}`, outlineOffset: -2 },
      }}
    >
      <AppIcon name="medal" sx={{ color: tokens.accent, '& svg': { width: iconSize.sm, height: iconSize.sm } }} />
      <Box sx={{ minWidth: 0 }}>
        <Typography component="span" sx={{ display: 'block', fontSize: 13, fontWeight: 700, color: tokens.fg }}>
          {plan.title_fa}
        </Typography>
        {expiry && (
          <Typography component="span" sx={{ display: 'block', fontSize: 10.5, color: tokens.faint, mt: '2px' }}>
            تا {expiry}
          </Typography>
        )}
        {usage && (
          <Typography component="span" sx={{ display: 'block', fontSize: 10.5, color: tokens.muted, mt: '2px' }}>
            {usage}
          </Typography>
        )}
      </Box>
    </Box>
  )
}

interface Props {
  settings: AppSettings
  onChange: (next: AppSettings) => void
}

/**
 * The real settings list — every row writes to `PATCH /api/app/settings`.
 *
 * Changes apply optimistically and roll back if the request fails, with the
 * failure toast carrying a retry. The daily goal cycles through preset steps on
 * tap rather than opening a picker, which keeps the row a single control.
 */
export function SettingsList({ settings, onChange }: Props) {
  const toast = useToast()
  const [saving, setSaving] = useState(false)

  async function patch(next: Partial<AppSettings>) {
    if (saving) return
    const previous = settings
    onChange({ ...settings, ...next })   // optimistic
    setSaving(true)
    try {
      onChange(await updateSettings(next))
    } catch (e) {
      onChange(previous)                 // roll back to what the server still has
      toast.showRetry(errorMessage(e, 'ذخیرهٔ تنظیمات ناموفق بود.'), () => void patch(next))
    } finally {
      setSaving(false)
    }
  }

  function cycleGoal() {
    const i = GOAL_STEPS.indexOf(settings.dailyGoalMinutes)
    const next = GOAL_STEPS[(i + 1) % GOAL_STEPS.length]
    void patch({ dailyGoalMinutes: next })
  }

  const rowSx = {
    display: 'grid',
    gridTemplateColumns: '18px 1fr auto',
    gap: '10px',
    alignItems: 'center',
    width: '100%',
    p: '13px 14px',
    borderBottom: `1px solid ${tokens.border}`,
    fontSize: 13,
    fontWeight: 600,
    '&:last-of-type': { borderBottom: 'none' },
  } as const

  const buttonRowSx = {
    ...rowSx,
    backgroundColor: 'transparent',
    border: 0,
    borderBottom: `1px solid ${tokens.border}`,
    cursor: 'pointer',
    textAlign: 'start',
    color: 'inherit',
    fontFamily: 'inherit',
    '&:active': { backgroundColor: tokens.aquaPale },
    '&:focus-visible': { outline: `2px solid ${tokens.teal}`, outlineOffset: -2 },
  } as const

  const icon = (name: IconName) => (
    <AppIcon name={name} sx={{ color: tokens.accent, '& svg': { width: iconSize.sm, height: iconSize.sm } }} />
  )

  const valueSx = { color: tokens.muted, fontSize: 11, fontWeight: 500 } as const

  return (
    <Card className="ta-settings-list" p={0} surface={tokens.surface} sx={{ overflow: 'hidden', borderRadius: '18px' }}>
      <PlanRow />

      {/* Daily goal — cycles through the preset steps */}
      <Box component="button" type="button" onClick={cycleGoal} disabled={saving} sx={buttonRowSx}>
        {icon('target')}
        <Box component="span">هدف روزانه</Box>
        <Typography component="span" sx={valueSx}>
          {toFa(settings.dailyGoalMinutes)} دقیقه
        </Typography>
      </Box>

      {/* Smart reminders */}
      <Box component="label" sx={{ ...rowSx, cursor: 'pointer' }}>
        {icon('bell')}
        <Box component="span">یادآوری‌های هوشمند</Box>
        <Switch
          size="small"
          checked={settings.smartReminders}
          disabled={saving}
          onChange={(e) => void patch({ smartReminders: e.target.checked })}
          slotProps={{ input: { 'aria-label': 'یادآوری‌های هوشمند' } }}
        />
      </Box>

      {/* Language */}
      <Box
        component="button"
        type="button"
        onClick={() => void patch({ language: settings.language === 'fa' ? 'en' : 'fa' })}
        disabled={saving}
        sx={buttonRowSx}
      >
        {icon('globe')}
        <Box component="span">زبان</Box>
        <Typography component="span" sx={valueSx}>
          {settings.language === 'fa' ? 'فارسی' : 'English'}
        </Typography>
      </Box>

      {/* Privacy */}
      <Box component="label" sx={{ ...rowSx, cursor: 'pointer' }}>
        {icon('shield')}
        <Box component="span">اشتراک‌گذاری پیشرفت</Box>
        <Switch
          size="small"
          checked={settings.shareProgress}
          disabled={saving}
          onChange={(e) => void patch({ shareProgress: e.target.checked })}
          slotProps={{ input: { 'aria-label': 'اشتراک‌گذاری پیشرفت' } }}
        />
      </Box>
    </Card>
  )
}
