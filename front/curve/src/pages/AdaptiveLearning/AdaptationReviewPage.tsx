import { useCallback, useEffect, useMemo, useState } from 'react'
import { Box, Typography } from '@mui/material'
import { useNavigate, useParams } from 'react-router-dom'
import { tokens } from '../../theme/tokens'
import { BackHeader } from '../../shared/components/AppHeader'
import { PrimaryButton, SecondaryButton } from '../../shared/components/Buttons'
import { ErrorState } from '../../shared/components/ErrorState'
import { useDocumentTitle } from '../../shared/hooks/useDocumentTitle'
import { ApiError, errorMessage } from '../../shared/api/client'
import {
  applyAdaptationProposal,
  generateAdaptationProposal,
  getActiveRoadmap,
  getCurrentAdaptationProposal,
  getSession,
} from '../../shared/api/adaptiveLearningApi'
import { mapOperationsToRows, totalMinutesAfterSelection, totalMinutesLabel } from '../../shared/api/adaptiveLearningMappers'
import type { AdaptationProposalResponse } from '../../shared/types/adaptiveLearning'
import { MarkdownText } from '../../shared/components/MarkdownText'

type Phase = 'loading' | 'ready' | 'error'

/** Fetches (or generates) the session's pending adaptation proposal and lets
 * the learner select which mastery-driven changes to apply. */
export function AdaptationReviewPage() {
  const { id: sessionId = '' } = useParams()
  const nav = useNavigate()
  useDocumentTitle('تغییرات پیشنهادی مسیر')

  const [phase, setPhase] = useState<Phase>('loading')
  const [proposal, setProposal] = useState<AdaptationProposalResponse | null>(null)
  const [baseMinutes, setBaseMinutes] = useState(0)
  const [expectedVersion, setExpectedVersion] = useState(0)
  const [selectedIds, setSelectedIds] = useState<Set<string>>(new Set())
  const [error, setError] = useState<string | null>(null)
  const [staleNotice, setStaleNotice] = useState(false)
  const [applying, setApplying] = useState(false)

  const load = useCallback(async () => {
    setPhase('loading')
    setError(null)
    try {
      const [session, roadmap] = await Promise.all([getSession(sessionId), getActiveRoadmap(sessionId)])
      setExpectedVersion(session.roadmap_version)
      setBaseMinutes(roadmap.total_minutes)

      let current: AdaptationProposalResponse
      try {
        current = await getCurrentAdaptationProposal(sessionId)
      } catch (e: unknown) {
        if (!(e instanceof ApiError) || e.code !== 'PROPOSAL_NOT_FOUND') throw e
        current = await generateAdaptationProposal(sessionId)
      }
      setProposal(current)
      setSelectedIds(new Set(current.operations.map((op) => op.id)))
      setPhase('ready')
    } catch (e: unknown) {
      setPhase('error')
      setError(errorMessage(e, 'بارگذاری تغییرات پیشنهادی ناموفق بود.'))
    }
  }, [sessionId])

  useEffect(() => {
    void load()
  }, [load])

  const rows = useMemo(() => (proposal ? mapOperationsToRows(proposal.operations) : []), [proposal])
  const afterMinutes = useMemo(
    () => (proposal ? totalMinutesAfterSelection(baseMinutes, proposal.operations, selectedIds) : baseMinutes),
    [proposal, baseMinutes, selectedIds],
  )

  const toggle = useCallback((id: string) => {
    setSelectedIds((prev) => {
      const next = new Set(prev)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })
  }, [])

  const apply = useCallback(
    async (operationIds: string[]) => {
      if (!proposal) return
      setApplying(true)
      setError(null)
      setStaleNotice(false)
      try {
        await applyAdaptationProposal(sessionId, proposal.id, {
          operation_ids: operationIds,
          expected_version: expectedVersion,
        })
        nav(`/app/learn/${sessionId}`)
      } catch (e: unknown) {
        if (e instanceof ApiError && e.status === 409) {
          setStaleNotice(true)
          void load()
        } else {
          setError(errorMessage(e, 'اعمال تغییرات ناموفق بود.'))
        }
      } finally {
        setApplying(false)
      }
    },
    [proposal, sessionId, expectedVersion, nav, load],
  )

  return (
    <Box className="ta-stagger">
      <BackHeader title="تغییرات پیشنهادی مسیر" subtitle="بر اساس عملکردت در این گام" onBack={() => nav(`/app/learn/${sessionId}`)} />

      {phase === 'loading' && (
        <Typography sx={{ textAlign: 'center', color: tokens.muted, fontSize: 12, mt: '24px' }}>
          در حال بررسی تغییرات پیشنهادی…
        </Typography>
      )}

      {phase === 'error' && <ErrorState message={error ?? 'خطایی رخ داد.'} onRetry={() => void load()} />}

      {phase === 'ready' && proposal && (
        <Box sx={{ display: 'grid', gap: '14px' }}>
          {staleNotice && (
            <Typography role="alert" sx={{ fontSize: 12, color: tokens.error1, textAlign: 'center' }}>
              این مسیر جای دیگری تغییر کرده بود؛ نسخهٔ تازه را بارگذاری کردیم.
            </Typography>
          )}

          {rows.length === 0 && (
            <Typography sx={{ fontSize: 13, color: tokens.muted, textAlign: 'center', mt: '16px' }}>
              در حال حاضر تغییری برای این مسیر پیشنهاد نمی‌شود.
            </Typography>
          )}

          <Box sx={{ display: 'grid', gap: '8px' }}>
            {rows.map((row) => {
              const checked = selectedIds.has(row.id)
              return (
                <Box
                  key={row.id}
                  component="label"
                  sx={{
                    display: 'grid',
                    gridTemplateColumns: '20px 1fr auto',
                    gap: '10px',
                    alignItems: 'start',
                    p: '13px',
                    borderRadius: '14px',
                    border: `1px solid ${checked ? tokens.teal : tokens.border}`,
                    backgroundColor: checked ? tokens.aquaPale : tokens.surface,
                    cursor: 'pointer',
                  }}
                >
                  <Box
                    component="input"
                    type="checkbox"
                    checked={checked}
                    onChange={() => toggle(row.id)}
                    sx={{ mt: '3px' }}
                  />
                  <Box>
                    <Box sx={{ fontSize: 12, fontWeight: 800 }}>
                      {row.typeLabel} · <MarkdownText component="span" variant="inline" color="inherit" sx={{ fontSize: 'inherit' }}>{row.title}</MarkdownText>
                    </Box>
                    <MarkdownText variant="compact" color={tokens.muted} sx={{ fontSize: 11, mt: '2px' }}>{row.reason}</MarkdownText>
                  </Box>
                  <Typography sx={{ fontSize: 11, fontWeight: 700, color: tokens.tealDark, flex: 'none' }}>
                    {row.deltaLabel}
                  </Typography>
                </Box>
              )
            })}
          </Box>

          {rows.length > 0 && (
            <Box sx={{ display: 'flex', justifyContent: 'space-between', fontSize: 12, color: tokens.muted, px: '2px' }}>
              <span>زمان فعلی: {totalMinutesLabel(baseMinutes)}</span>
              <span>زمان پس از اعمال: {totalMinutesLabel(afterMinutes)}</span>
            </Box>
          )}

          {error && (
            <Typography role="alert" sx={{ fontSize: 12, color: tokens.error1, textAlign: 'center' }}>
              {error}
            </Typography>
          )}

          <Box sx={{ display: 'grid', gap: '8px' }}>
            <PrimaryButton disabled={applying || rows.length === 0} onClick={() => void apply([...selectedIds])}>
              {applying ? 'در حال اعمال…' : 'اعمال تغییرهای انتخاب‌شده'}
            </PrimaryButton>
            <SecondaryButton disabled={applying} onClick={() => void apply([])}>
              حفظ مسیر فعلی
            </SecondaryButton>
          </Box>
        </Box>
      )}
    </Box>
  )
}
