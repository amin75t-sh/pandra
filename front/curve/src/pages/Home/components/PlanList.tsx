import type { ReactNode } from 'react'
import { Fragment } from 'react'
import { Box, Button, Typography } from '@mui/material'
import { useNavigate } from 'react-router-dom'
import { tokens, radii } from '../../../theme/tokens'
import { Card } from '../../../shared/components/Card'
import { AppIcon } from '../../../shared/icons/AppIcon'
import { MarkdownText } from '../../../shared/components/MarkdownText'
import { toFa } from '../../../utils/faDigits'
import pandaCoin from '../../../assets/panda-coin.png'

/** `locked` rows are later steps of the staircase: they open the roadmap,
 * which explains the lock, rather than the lesson itself. */
interface PlanRow { nodeId: string; header: string; locked?: boolean }

/** Coins awarded per finished lesson node — flat reward, no per-node field from the API yet. */
const LESSON_COIN_REWARD = 24

function Divider() {
  return <Box sx={{ height: '1px', flexShrink: 0, backgroundColor: tokens.border }} />
}

export function PlanList({
  items,
  roadmapId,
  title,
  meta,
}: {
  items: PlanRow[]
  roadmapId: string
  title: string
  meta: ReactNode
}) {
  const nav = useNavigate()
  const openRow = (item: PlanRow) =>
    nav(item.locked ? `/app/roadmap/${roadmapId}` : `/app/roadmap/${roadmapId}/lesson/${item.nodeId}`)

  return (
    <Card
      className="ta-plan-list"
      surface={tokens.surface}
      sx={{
        display: 'flex',
        flexDirection: 'column',
        gap: '12px',
        p: '12px',
        border: `1px solid ${tokens.border}`,
        borderRadius: `${radii.md}px`,
      }}
    >
      <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
        <Typography component="h2" sx={{ m: 0, fontSize: 15, lineHeight: '23px', fontWeight: 700, letterSpacing: '-0.3px', color: tokens.fg }}>
          {title}
        </Typography>
        <Typography component="span" sx={{ color: tokens.accentMuted, fontSize: 11, lineHeight: '17px', whiteSpace: 'nowrap' }}>
          {meta}
        </Typography>
      </Box>

      <Divider />

      {items.map((item, i) => (
        <Fragment key={item.nodeId}>
          <Box
            role="button"
            tabIndex={0}
            onClick={() => openRow(item)}
            onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); openRow(item) } }}
            className="ta-plan-item"
            sx={{
              display: 'flex',
              justifyContent: 'space-between',
              alignItems: 'center',
              gap: '10px',
              minHeight: 32,
              cursor: 'pointer',
              outline: 'none',
              '&:focus-visible': { boxShadow: `inset 0 0 0 2px ${tokens.accent}`, borderRadius: '10px' },
            }}
          >
            <Box sx={{ display: 'flex', alignItems: 'center', gap: '8px', minWidth: 0 }}>
              <Box sx={{ width: 10, height: 10, borderRadius: '50%', backgroundColor: tokens.primary3, flex: 'none' }} />
              <MarkdownText
                component="strong"
                variant="inline"
                color={tokens.accent}
                sx={{
                  minWidth: 0,
                  fontSize: 13,
                  lineHeight: '20px',
                  fontWeight: 400,
                  overflowWrap: 'anywhere',
                  display: '-webkit-box',
                  WebkitLineClamp: 2,
                  WebkitBoxOrient: 'vertical',
                  overflow: 'hidden',
                  '& p': { m: 0, display: '-webkit-box', WebkitLineClamp: 2, WebkitBoxOrient: 'vertical', overflow: 'hidden' },
                }}
              >
                {item.header}
              </MarkdownText>
            </Box>

            <Box sx={{ display: 'flex', alignItems: 'center', gap: '8px', flex: 'none' }}>
              <Box
                sx={{
                  display: 'flex',
                  alignItems: 'center',
                  gap: '4px',
                  padding: '4px 8px',
                  minHeight: 32,
                  borderRadius: '9999px',
                  backgroundColor: tokens.primary3,
                }}
              >
                <Typography component="span" sx={{ color: tokens.accentOn, fontSize: 11, lineHeight: '20px' }}>
                  {toFa(LESSON_COIN_REWARD)}
                </Typography>
                <Box component="img" src={pandaCoin} alt="" sx={{ width: 24, height: 24, borderRadius: '50%', objectFit: 'cover', flex: 'none' }} />
              </Box>
              <Box sx={{ width: 20, height: 20, display: 'grid', placeItems: 'center', color: tokens.accent, flex: 'none' }}>
                <AppIcon name="chevron" sx={{ '& svg': { width: 14, height: 14 } }} />
              </Box>
            </Box>
          </Box>
          {i < items.length - 1 && <Divider />}
        </Fragment>
      ))}

      <Button
        variant="contained"
        disableElevation
        fullWidth
        onClick={() => nav(`/app/roadmap/${roadmapId}`)}
        endIcon={<AppIcon name="chevron" sx={{ '& svg': { width: 14, height: 14, transform: 'rotate(-90deg)' } }} />}
        sx={{
          minHeight: 36,
          py: '4px',
          px: '8px',
          gap: '4px',
          borderRadius: '9999px',
          fontSize: 12,
          lineHeight: '19px',
          fontWeight: 400,
          textTransform: 'none',
        }}
      >
        مشاهده همه دروس
      </Button>
    </Card>
  )
}
