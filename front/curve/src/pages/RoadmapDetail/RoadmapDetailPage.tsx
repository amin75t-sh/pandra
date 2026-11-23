import { useCallback, useEffect, useRef, useState } from 'react'
import { Box, Typography } from '@mui/material'
import { useNavigate, useParams } from 'react-router-dom'
import { tokens } from '../../theme/tokens'
import { BOTTOM_NAV_OFFSET } from '../../theme/layout'
import { BackHeader } from '../../shared/components/AppHeader'
import { Card } from '../../shared/components/Card'
import { Chip } from '../../shared/components/Chip'
import { RobotAvatar } from '../../shared/components/RobotAvatar'
import { PrimaryButton, SecondaryButton } from '../../shared/components/Buttons'
import { GeneratingLoader } from '../../shared/components/GeneratingLoader'
import { SectionTitle } from '../../shared/components/SectionTitle'
import { AppIcon } from '../../shared/icons/AppIcon'
import { toFa } from '../../utils/faDigits'
import { getRoadmap, rebuildRoadmap } from '../../shared/api/roadmapApi'
import { markGenerationSeen } from '../../shared/api/accountApi'
import type { Roadmap } from '../../shared/api/roadmapApi'
import { currentStepIndex, mapNodesToSteps, roadmapRebuildAction, LEVEL_LABEL } from '../../shared/api/roadmapMappers'
import { useToast } from '../../shared/components/Toast'
import { errorMessage } from '../../shared/api/client'
import { useDocumentTitle } from '../../shared/hooks/useDocumentTitle'
import { SubjectIcon } from '../../shared/icons/LineIcon'
import { RoadStep } from './components/RoadStep'
import { MarkdownText } from '../../shared/components/MarkdownText'
import { useBambooPrice } from '../../shared/hooks/useBambooBalance'
import { ROADMAP_NODE_FEATURE_KEY } from '../../shared/api/billingMappers'

/** Roadmap detail — real backend roadmap: hero, AI insight, node timeline. */
export function RoadmapDetailPage() {
  const nav = useNavigate()
  const toast = useToast()
  const { id } = useParams()
  const [rm, setRm] = useState<Roadmap | null>(null)
  const [error, setError] = useState<string | null>(null)
  // What opening a not-yet-generated lesson costs, shown on each such step.
  const lessonPrice = useBambooPrice(ROADMAP_NODE_FEATURE_KEY)
  const rebuildStartedFor = useRef<string | null>(null)

  useDocumentTitle(rm ? rm.roadmap_title || rm.user_request : null)

  const load = useCallback(async () => {
    if (!id) return
    setError(null)
    setRm(null)
    try {
      const loaded = await getRoadmap(id)
      const action = roadmapRebuildAction(loaded)
      if (action.kind === 'redirect') {
        nav(`/app/roadmap/${action.roadmapId}`, { replace: true })
        return
      }
      if (action.kind === 'rebuild') {
        if (rebuildStartedFor.current === id) return
        rebuildStartedFor.current = id
        const replacement = await rebuildRoadmap(id)
        nav(`/app/roadmap/${replacement.replacement_roadmap_id}`, { replace: true })
        return
      }
      setRm(loaded)
      // The roadmap is on screen: cancel any pending "roadmap ready" push.
      void markGenerationSeen({ roadmapId: id }).catch(() => undefined)
    } catch (e: unknown) {
      rebuildStartedFor.current = null
      setError(errorMessage(e, 'بارگذاری نقشه ناموفق بود.'))
    }
  }, [id, nav])

  useEffect(() => {
    void load()
  }, [load])

  const openNode = (nodeId: string) => nav(`/app/roadmap/${id}/lesson/${nodeId}`)

  if (error) {
    return (
      <Box className="ta-stagger">
        <BackHeader title="نقشهٔ راه" onBack={() => nav(-1)} />
        <Box sx={{ textAlign: 'center', mt: '40px' }}>
          <Typography sx={{ color: tokens.muted, fontSize: 13, mb: '12px' }}>{error}</Typography>
          <PrimaryButton onClick={() => void load()}>تلاش دوباره</PrimaryButton>
        </Box>
      </Box>
    )
  }

  if (!rm) {
    return (
      <Box className="ta-stagger">
        <BackHeader title="نقشهٔ راه" onBack={() => nav(-1)} />
        <GeneratingLoader
          title="در حال آماده‌سازی نقشهٔ راه"
          subtitle="مراحل این مسیر یادگیری را می‌چینم؛ چند لحظه صبر کن."
        />
      </Box>
    )
  }

  const subtitle = [rm.detected_book, rm.detected_grade].filter(Boolean).join('، ')
  const steps = mapNodesToSteps(rm.nodes)
  const current = currentStepIndex(rm.nodes)
  // The main action follows the staircase: start, carry on, or (all done) review.
  const nextNode = rm.nodes[current] ?? rm.nodes[0]
  const nextLabel = current === 0
    ? 'شروع مرحلهٔ اول'
    : current > 0
      ? `ادامه: مرحلهٔ ${toFa(current + 1)}`
      : 'مرور از مرحلهٔ اول'
  const doneCount = steps.filter((st) => st.state === 'done').length

  // A locked step explains itself instead of opening.
  const openStep = (index: number) => {
    if (steps[index].state === 'locked') {
      toast.show(`اول «مرحلهٔ ${toFa(current + 1)}» را کامل کن تا این مرحله باز شود.`)
      return
    }
    openNode(rm.nodes[index].id)
  }

  return (
    <Box className="ta-stagger">
      <BackHeader
        title={<MarkdownText component="span" variant="inline" color={tokens.accentOn} sx={{ fontSize: 14, fontWeight: 800, lineHeight: 1.45 }}>{rm.roadmap_title || rm.user_request}</MarkdownText>}
        subtitle={subtitle || undefined}
        onBack={() => nav(-1)}
      />

      {/* Goal hero */}
      <Card className="ta-goal-hero" p="16px" sx={{ display: 'grid', gridTemplateColumns: '52px 1fr', gap: '13px', alignItems: 'start', mb: '14px' }}>
        <RobotAvatar size={52} radius={16} />
        <Box sx={{ minWidth: 0 }}>
          {rm.detected_subject && (
            <Box sx={{ display: 'inline-flex', alignItems: 'center', gap: '5px', color: tokens.accent, fontSize: 11, fontWeight: 700, mb: '4px' }}>
              <SubjectIcon subject={rm.detected_subject} size={14} strokeWidth={2} />
              {rm.detected_subject}
            </Box>
          )}
          <MarkdownText component="h2" variant="inline" sx={{ m: '0 0 6px', fontSize: 16, fontWeight: 700, letterSpacing: '-0.02em' }}>
            {rm.roadmap_title || rm.user_request}
          </MarkdownText>
          {rm.roadmap_summary && (
            <MarkdownText variant="compact" color={tokens.muted} sx={{ m: '0 0 10px', fontSize: 12, lineHeight: 1.7 }}>
              {rm.roadmap_summary}
            </MarkdownText>
          )}
          <Box sx={{ display: 'flex', gap: '6px', flexWrap: 'wrap' }}>
            <Chip icon="map" variant="origin">{toFa(rm.nodes.length)} مرحله</Chip>
            <Chip icon="chart" variant="xp">{LEVEL_LABEL[rm.level] ?? rm.level}</Chip>
            <Chip icon="chat" variant="live">از گفتگو</Chip>
          </Box>
        </Box>
      </Card>

      {/* AI insight */}
      <Card className="ta-insight-card" p="14px" sx={{ display: 'grid', gridTemplateColumns: '46px 1fr', gap: '11px', alignItems: 'center', mb: '20px' }}>
        <RobotAvatar size={46} radius={15} />
        <Box>
          <Typography component="h2" sx={{ m: 0, fontSize: 13 }}>
            مرحله‌ها یکی‌یکی باز می‌شوند
          </Typography>
          <Typography sx={{ m: '2px 0 0', color: tokens.muted, fontSize: 11 }}>
            درس هر مرحله را که کامل کنی، مرحلهٔ بعد باز می‌شود.
          </Typography>
        </Box>
      </Card>

      <Box className="ta-roadmap-title">
        <SectionTitle title="مراحل" meta={`${toFa(doneCount)} از ${toFa(rm.nodes.length)} مرحله`} />
      </Box>

      {/* Journey timeline — each step opens its lesson */}
      <Box
        className="ta-roadmap"
        sx={{
          position: 'relative',
          paddingInlineStart: '34px',
          '&::before': {
            content: '""',
            position: 'absolute',
            top: '24px',
            bottom: '30px',
            insetInlineStart: '13px',
            width: '2px',
            background: `linear-gradient(${tokens.teal} 0 22%, ${tokens.primaryLow})`,
            borderRadius: '2px',
          },
        }}
      >
        {rm.nodes.map((node, i) => (
          <Box
            key={node.id}
            role="button"
            tabIndex={0}
            aria-disabled={steps[i].state === 'locked' || undefined}
            onClick={() => openStep(i)}
            onKeyDown={(e) => {
              if (e.key === 'Enter' || e.key === ' ') {
                e.preventDefault()
                openStep(i)
              }
            }}
            sx={{ cursor: 'pointer', outline: 'none', '&:focus-visible': { borderRadius: '18px', boxShadow: `0 0 0 2px ${tokens.teal}` } }}
          >
            <RoadStep step={steps[i]} index={i}
              price={rm.nodes[i].has_lesson || rm.nodes[i].completed ? null : lessonPrice} />
          </Box>
        ))}
      </Box>

      {/* The next step stays one tap away however far down the list is
          scrolled: a direct child of the page, it sticks just above the
          bottom nav until its own place in the flow scrolls into view. */}
      <Box
        sx={{
          position: 'sticky',
          bottom: `calc(${BOTTOM_NAV_OFFSET} + 8px)`,
          zIndex: 5,
          pt: '12px',
          mt: '4px',
          background: `linear-gradient(to top, ${tokens.bg} 70%, transparent)`,
        }}
      >
        <PrimaryButton
          startIcon={<AppIcon name="focus" sx={{ '& svg': { width: 19, height: 19 } }} />}
          onClick={() => nextNode && openNode(nextNode.id)}
        >
          {nextLabel}
          {nextNode && !nextNode.has_lesson && !nextNode.completed && lessonPrice != null
            ? ` · ${toFa(lessonPrice)} بامبو` : ''}
        </PrimaryButton>
      </Box>

      <Box className="ta-road-actions" sx={{ display: 'grid', gap: '10px', mt: '10px' }}>
        <SecondaryButton startIcon={<AppIcon name="chat" sx={{ '& svg': { width: 19, height: 19 } }} />} onClick={() => nav('/app/tutor')}>
          پرسش از پاندرابات
        </SecondaryButton>
      </Box>
    </Box>
  )
}
